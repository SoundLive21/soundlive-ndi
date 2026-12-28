// ESP32-S3 / Arduino-ESP32 3.x et suivants. Aucun Wi-Fi, Ethernet ou serveur.
#include <Arduino.h>
#include <USB.h>
#include <USBMIDI.h>
#include <tusb.h>
#include <Update.h>
#include <Preferences.h>
#include <MD5Builder.h>
#include <esp_ota_ops.h>
#include <driver/gpio.h>
#include <stdio.h>
#include "config.h"
#include "MotionProfile.h"
#include "ServoCalibration.h"

using namespace DockConfig;
using namespace DockMotion;

AxisConfig PAN=PAN_DEFAULT,TILT=TILT_DEFAULT;
bool calibrationConfirmed=CALIBRATION_CONFIRMED;
int calibrationPin=-1;
uint32_t calibrationStarted=0;
constexpr uint32_t CAL_TEST_MS=1800;
uint32_t receivedCdc=0, receivedMidi=0, repliesGenerated=0;
const char* lastTestAxis="NONE";
unsigned lastTestUs=0;
const char* lastTestResult="NONE";

bool validAxisConfig(const DockConfig::AxisConfig& a);
void applyCalibration(const ServoCalibration::Record& r);
uint32_t pulseDuty(const DockConfig::AxisConfig& a, double position);
bool beginMove(const DockMotion::Command& c);
void requestMove(const DockMotion::Command& c);
void handleCommand(const DockMotion::Command& c);

#if ARDUINO_USB_MODE || ARDUINO_USB_CDC_ON_BOOT
#error "V16 requires USBMode=default and CDCOnBoot=default (disabled)"
#endif
USBCDC dockSerial(0);
USBMIDI dockMidi("SoundLive Dock");
bool midiReply=false;
constexpr unsigned MIDI_TX_CAPACITY = 256;
midiEventPacket_t midiTx[MIDI_TX_CAPACITY];
unsigned midiTxHead = 0, midiTxTail = 0;

void sendMidi(const char* text) {
  uint8_t frame[512];
  const size_t length = strlen(text);
  if (length > sizeof(frame) - 3) return;
  const size_t frameLength = length + 3;
  const unsigned freePackets = (midiTxTail + MIDI_TX_CAPACITY - midiTxHead - 1) % MIDI_TX_CAPACITY;
  if ((frameLength + 2) / 3 > freePackets) return;
  frame[0] = 0xf0;
  frame[1] = 0x7d;
  memcpy(frame + 2, text, length);
  frame[frameLength - 1] = 0xf7;
  for (size_t i = 0; i < frameLength; i += 3) {
    const size_t remaining = frameLength - i;
    midiTx[midiTxHead] = {
      uint8_t(remaining > 3 ? 4 : 4 + remaining), frame[i],
      uint8_t(remaining > 1 ? frame[i + 1] : 0),
      uint8_t(remaining > 2 ? frame[i + 2] : 0),
    };
    midiTxHead = (midiTxHead + 1) % MIDI_TX_CAPACITY;
  }
}

void serviceMidiTx() {
  if (!tud_mounted()) {
    midiTxHead = midiTxTail = 0;
    return;
  }
  for (unsigned budget = 32; budget && midiTxTail != midiTxHead; --budget) {
    if (!dockMidi.writePacket(&midiTx[midiTxTail])) break;
    midiTxTail = (midiTxTail + 1) % MIDI_TX_CAPACITY;
  }
}

AxisProfile panAxis, tiltAxis;
bool configured = false, armed = false, panAttached = false, tiltAttached = false;
bool pending = false;
Command pendingMove;
double activePanSpeed = PAN.defaultSpeed, activeTiltSpeed = TILT.defaultSpeed;
uint32_t lastUpdateUs = 0;
char rxLine[LINE_CAPACITY];
unsigned rxLength = 0;
bool discardLine = false;

// Reponses tamponnees : un moniteur absent ou lent ne bloque pas la rampe.
constexpr unsigned TX_CAPACITY = 1024;
char txBuffer[TX_CAPACITY];
unsigned txHead = 0, txTail = 0;
uint32_t txDropped = 0;

void reply(const char* text) {
  ++repliesGenerated;
  if(midiReply){sendMidi(text);return;}
  const unsigned length = strlen(text);
  const unsigned freeBytes = (txTail + TX_CAPACITY - txHead - 1) % TX_CAPACITY;
  if (length + 1 > freeBytes) { ++txDropped; return; }
  for (unsigned i = 0; i < length; ++i) {
    txBuffer[txHead] = text[i]; txHead = (txHead + 1) % TX_CAPACITY;
  }
  txBuffer[txHead] = '\n'; txHead = (txHead + 1) % TX_CAPACITY;
}

void serviceTx() {
  unsigned budget = SERIAL_TX_BUDGET;
  while (budget && txTail != txHead) {
    const int room = dockSerial.availableForWrite();
    if (room <= 0) break;
    unsigned n = txHead > txTail ? txHead - txTail : TX_CAPACITY - txTail;
    if (n > budget) n = budget;
    if (n > static_cast<unsigned>(room)) n = static_cast<unsigned>(room);
    const size_t sent = dockSerial.write(reinterpret_cast<const uint8_t*>(txBuffer + txTail), n);
    if (!sent) break;
    txTail = (txTail + sent) % TX_CAPACITY;
    budget -= sent;
  }
}

bool validAxisConfig(const AxisConfig& a) {
  const double values[] = { a.minDeg, a.maxDeg, a.pulseAtMinUs, a.pulseAtMaxUs,
    a.initialDeg, a.homeDeg, a.defaultSpeed, a.maxSpeed, a.maxAccel, a.maxJerk };
  for (double v : values) if (!finiteNumber(v)) return false;
  if (a.gpio < 0 || !GPIO_IS_VALID_OUTPUT_GPIO(a.gpio)) return false;
  const double periodUs = 1000000.0 / PWM_HZ;
  return a.maxDeg > a.minDeg && a.maxDeg - a.minDeg <= 720.0 &&
    a.initialDeg >= a.minDeg && a.initialDeg <= a.maxDeg &&
    a.homeDeg >= a.minDeg && a.homeDeg <= a.maxDeg &&
    a.pulseAtMinUs > 0.0 && a.pulseAtMinUs < periodUs &&
    a.pulseAtMaxUs > 0.0 && a.pulseAtMaxUs < periodUs &&
    a.pulseAtMinUs != a.pulseAtMaxUs &&
    a.defaultSpeed >= 0.1 && a.defaultSpeed <= a.maxSpeed &&
    a.maxSpeed <= 120.0 && a.maxAccel > 0.0 && a.maxAccel <= 720.0 &&
    a.maxJerk > 0.0 && a.maxJerk <= 7200.0;
}

bool configurationValid() {
  if (SIMULATION_MODE) return true;
  return calibrationConfirmed && PWM_HZ > 0 && PWM_HZ <= 1000 &&
    PWM_BITS >= 1 && PWM_BITS <= 14 && UPDATE_US >= 1000 &&
    finiteNumber(BRAKE_SECONDS) && BRAKE_SECONDS >= 0.05 && BRAKE_SECONDS <= 5.0 &&
    PAN.gpio != TILT.gpio && validAxisConfig(PAN) && validAxisConfig(TILT);
}

void stopCalibrationPulse() {
  if(calibrationPin>=0){ledcWrite(calibrationPin,0);ledcDetach(calibrationPin);pinMode(calibrationPin,OUTPUT);digitalWrite(calibrationPin,LOW);calibrationPin=-1;}
}
void applyCalibration(const ServoCalibration::Record& r) {
  PAN=PAN_DEFAULT;TILT=TILT_DEFAULT;
  PAN.pulseAtMinUs=r.panMin;PAN.pulseAtMaxUs=r.panMax;
  TILT.pulseAtMinUs=r.tiltMin;TILT.pulseAtMaxUs=r.tiltMax;
  calibrationConfirmed=true;configured=configurationValid();
  panAxis.reset(PAN.initialDeg);tiltAxis.reset(TILT.initialDeg);
}
void loadCalibration() {
  Preferences prefs;
  ServoCalibration::Record record{};
  if(prefs.begin("dock-cal",true)){
    size_t read=prefs.getBytesLength("pwm")==sizeof(record)?prefs.getBytes("pwm",&record,sizeof(record)):0;
    prefs.end();
    if(read==sizeof(record)&&ServoCalibration::valid(record))applyCalibration(record);
  }
}
void releaseOutputs() {
  stopCalibrationPulse();
  if (panAttached) {
    ledcWrite(PAN.gpio, 0); ledcDetach(PAN.gpio);
    pinMode(PAN.gpio, OUTPUT); digitalWrite(PAN.gpio, LOW);
  }
  if (tiltAttached) {
    ledcWrite(TILT.gpio, 0); ledcDetach(TILT.gpio);
    pinMode(TILT.gpio, OUTPUT); digitalWrite(TILT.gpio, LOW);
  }
  panAttached = tiltAttached = armed = pending = false;
  panAxis.reset(panAxis.position()); tiltAxis.reset(tiltAxis.position());
}

uint32_t pulseDuty(const AxisConfig& a, double position) {
  const double ratio = clamp((position - a.minDeg) / (a.maxDeg - a.minDeg), 0.0, 1.0);
  const double pulseUs = a.pulseAtMinUs + ratio * (a.pulseAtMaxUs - a.pulseAtMinUs);
  const uint32_t maxDuty = (uint32_t(1) << PWM_BITS) - 1;
  return static_cast<uint32_t>(pulseUs * PWM_HZ * maxDuty / 1000000.0 + 0.5);
}

bool writeAxes() {
  if (SIMULATION_MODE) return true;
  const bool p = ledcWrite(PAN.gpio, pulseDuty(PAN, panAxis.position()));
  const bool t = ledcWrite(TILT.gpio, pulseDuty(TILT, tiltAxis.position()));
  if (!p || !t) {
    releaseOutputs(); reply("ERR PWM_OUTPUT_DISABLED"); return false;
  }
  return true;
}

bool beginMove(const Command& c) {
  AxisProfile nextPan = panAxis, nextTilt = tiltAxis;
  if (!nextPan.start(c.pan, c.panSpeed, PAN.maxAccel, PAN.maxJerk) ||
      !nextTilt.start(c.tilt, c.tiltSpeed, TILT.maxAccel, TILT.maxJerk)) return false;
  panAxis = nextPan; tiltAxis = nextTilt;
  activePanSpeed = c.panSpeed; activeTiltSpeed = c.tiltSpeed;
  return true;
}

void requestStop() {
  panAxis.stop(BRAKE_SECONDS); tiltAxis.stop(BRAKE_SECONDS);
}

void requestMove(const Command& c) {
  // Validation complete avant toute modification des deux axes.
  if (!validMove(c, PAN.minDeg, PAN.maxDeg, TILT.minDeg, TILT.maxDeg,
                 PAN.maxSpeed, TILT.maxSpeed)) { reply("ERR RANGE"); return; }
  if (panAxis.moving() || tiltAxis.moving()) {
    pendingMove = c; pending = true;
    requestStop();
    reply("OK QUEUED_AFTER_BRAKE");
  } else {
    pending = false;
    reply(beginMove(c) ? "OK MOVING" : "ERR PROFILE");
  }
}

void status() {
  const char* mode = !configured ? "NOT_CONFIGURED" : !armed ? "DISARMED" :
    (panAxis.braking() || tiltAxis.braking()) ? "BRAKING" :
    (panAxis.moving() || tiltAxis.moving()) ? "MOVING" : "IDLE";
  char out[384];
  snprintf(out, sizeof(out),
    "STATUS mode=%s pan_cmd=%.4f tilt_cmd=%.4f pan_target=%.4f tilt_target=%.4f "
    "pan_speed_limit=%.3f tilt_speed_limit=%.3f queued=%u tx_dropped=%lu feedback=NONE simulation=%u cal_test=%u calibrated=%u",
    mode, panAxis.position(), tiltAxis.position(),
    pending ? pendingMove.pan : panAxis.target(),
    pending ? pendingMove.tilt : tiltAxis.target(),
    pending ? pendingMove.panSpeed : activePanSpeed,
    pending ? pendingMove.tiltSpeed : activeTiltSpeed,
    pending ? 1u : 0u, static_cast<unsigned long>(txDropped), SIMULATION_MODE ? 1u : 0u, calibrationPin>=0?1u:0u, configured?1u:0u);
  reply(out);
}

void handleCommand(const Command& c) {
  if (c.kind == CommandKind::Status) { status(); return; }
  if (c.kind == CommandKind::Help) {
    reply("HELP ARM | DISARM | HOME | STOP | STATUS | MOVE pan_deg tilt_deg pan_deg_s tilt_deg_s");
    return;
  }
  if (c.kind == CommandKind::Disarm) {
    releaseOutputs(); reply("OK DISARMED_REALIGN_BEFORE_ARM"); return;
  }
  if (!configured) { reply("ERR NOT_CONFIGURED"); return; }
  if (c.kind == CommandKind::Arm) {
    if(calibrationPin>=0){reply("ERR CAL_TEST_ACTIVE");return;}
    if (armed) { reply("ERR ALREADY_ARMED"); return; }
    // L'operateur doit avoir aligne physiquement initialDeg AVANT ARM.
    panAxis.reset(PAN.initialDeg); tiltAxis.reset(TILT.initialDeg);
    pending = false;
    if (SIMULATION_MODE) {
      armed = true; lastUpdateUs = micros();
      reply("OK ARMED_SIMULATION_NO_PWM");
      return;
    }
    panAttached = ledcAttach(PAN.gpio, PWM_HZ, PWM_BITS);
    if (panAttached) tiltAttached = ledcAttach(TILT.gpio, PWM_HZ, PWM_BITS);
    if (!panAttached || !tiltAttached) {
      releaseOutputs(); reply("ERR PWM_ATTACH"); return;
    }
    armed = true; lastUpdateUs = micros();
    if (writeAxes()) reply("OK ARMED_ASSUMED_ALIGNMENT");
    return;
  }
  if (!armed) { reply("ERR NOT_ARMED"); return; }
  if (c.kind == CommandKind::Stop) {
    pending = false; requestStop(); reply("OK STOPPING"); return;
  }
  if (c.kind == CommandKind::Home) {
    Command home;
    home.kind = CommandKind::Move; home.pan = PAN.homeDeg; home.tilt = TILT.homeDeg;
    home.panSpeed = PAN.defaultSpeed; home.tiltSpeed = TILT.defaultSpeed;
    requestMove(home); return;
  }
  if (c.kind == CommandKind::Move) requestMove(c);
}

// USB serial OTA: ASCII chunks, inactive application partition only.
bool otaActive = false;
size_t otaRemaining = 0;
uint32_t otaLast = 0;
int hexDigit(char c) {
  if(c >= '0' && c <= '9') return c-'0';
  if(c >= 'a' && c <= 'f') return c-'a'+10;
  if(c >= 'A' && c <= 'F') return c-'A'+10;
  return -1;
}
void otaAbort() { Update.abort(); otaActive=false; otaRemaining=0; }
// Independently versioned application configuration, persisted in NVS.
Preferences softPrefs;
unsigned softVersion=1;
bool calibrationCommand(const char* line) {
  if(!strcmp(line,"CAL_INFO")){
    char out[180];snprintf(out,sizeof(out),"OK CAL_INFO calibrated=%u pan_min_us=%u pan_max_us=%u tilt_min_us=%u tilt_max_us=%u test=%u",
      configured?1u:0u,(unsigned)PAN.pulseAtMinUs,(unsigned)PAN.pulseAtMaxUs,(unsigned)TILT.pulseAtMinUs,(unsigned)TILT.pulseAtMaxUs,calibrationPin>=0?1u:0u);
    reply(out);return true;
  }
  if(!strcmp(line,"CAL_STOP")){stopCalibrationPulse();reply("OK CAL_STOP");return true;}
  if(strncmp(line,"CAL_TEST ",9)&&strncmp(line,"CAL_SET ",8)&&strcmp(line,"CAL_CLEAR"))return false;
  if(SIMULATION_MODE||armed||otaActive){reply("ERR CAL_DISARM_REQUIRED");return true;}
  if(!strncmp(line,"CAL_TEST ",9)){
    char axis[5]={},extra;unsigned pulse=0;
    if(sscanf(line+9,"%4s %u %c",axis,&pulse,&extra)!=2||!ServoCalibration::pulse(pulse)||(!(strcmp(axis,"PAN")==0)&&!(strcmp(axis,"TILT")==0))){reply("ERR CAL_TEST_RANGE");return true;}
    lastTestAxis=!strcmp(axis,"PAN")?"PAN":"TILT";lastTestUs=pulse;
    // One unloaded axis only, for an explicit pulse and a bounded time.
    stopCalibrationPulse();
    int pin=!strcmp(axis,"PAN")?PAN.gpio:TILT.gpio;
    if(!ledcAttach(pin,PWM_HZ,PWM_BITS)){lastTestResult="ATTACH_ERROR";reply("ERR CAL_PWM_ATTACH");return true;}
    calibrationPin=pin;calibrationStarted=millis();
    uint32_t duty=(uint32_t)(pulse*PWM_HZ*((1u<<PWM_BITS)-1u)/1000000.0+0.5);
    if(!ledcWrite(pin,duty)){lastTestResult="WRITE_ERROR";stopCalibrationPulse();reply("ERR CAL_PWM_WRITE");return true;}
    lastTestResult="OK";reply("OK CAL_TEST");return true;
  }
  stopCalibrationPulse();
  if(!strcmp(line,"CAL_CLEAR")){
    Preferences prefs;if(!prefs.begin("dock-cal",false)){reply("ERR CAL_NVS");return true;}
    bool ok=!prefs.isKey("pwm")||prefs.remove("pwm");prefs.end();
    if(!ok){reply("ERR CAL_NVS");return true;}
    PAN=PAN_DEFAULT;TILT=TILT_DEFAULT;calibrationConfirmed=false;configured=false;
    panAxis.reset(PAN.initialDeg);tiltAxis.reset(TILT.initialDeg);reply("OK CAL_CLEARED");return true;
  }
  unsigned a=0,b=0,c=0,d=0;char extra;
  if(sscanf(line+8,"%u %u %u %u %c",&a,&b,&c,&d,&extra)!=4||!ServoCalibration::valid(a,b,c,d)){reply("ERR CAL_RANGE");return true;}
  ServoCalibration::Record record{ServoCalibration::MAGIC,(uint16_t)a,(uint16_t)b,(uint16_t)c,(uint16_t)d};
  Preferences prefs;if(!prefs.begin("dock-cal",false)){reply("ERR CAL_NVS");return true;}
  bool ok=prefs.putBytes("pwm",&record,sizeof(record))==sizeof(record);prefs.end();
  if(!ok){reply("ERR CAL_NVS");return true;}
  applyCalibration(record);reply(configured?"OK CAL_SAVED":"ERR CAL_CONFIG");return true;
}

// Read-only LEDC software diagnostic, not physical servo feedback.
unsigned pwmPulseUs(int pin,bool attached) {
  if(!attached || SIMULATION_MODE) return 0;
  const uint32_t duty=ledcRead(pin);
  const uint32_t hz=ledcReadFreq(pin);
  if(!hz || !duty)return 0;
  return (unsigned)(duty*1000000.0/(hz*((1u<<PWM_BITS)-1u))+0.5);
}
void diagnostic() {
  const unsigned pan=pwmPulseUs(PAN.gpio,panAttached || calibrationPin==PAN.gpio);
  const unsigned tilt=pwmPulseUs(TILT.gpio,tiltAttached || calibrationPin==TILT.gpio);
  char out[384];
  snprintf(out,sizeof(out),
    "OK DIAG uptime_ms=%lu rx_cdc=%lu rx_midi=%lu replies=%lu tx_dropped=%lu ready=%u calibrated=%u armed=%u simulation=%u ota=%u pan_gpio=%d tilt_gpio=%d pan_us=%u tilt_us=%u test=%u last_axis=%s last_us=%u last_result=%s feedback=NONE",
    (unsigned long)millis(),(unsigned long)receivedCdc,(unsigned long)receivedMidi,
    (unsigned long)repliesGenerated,(unsigned long)txDropped,
    configured&&!armed&&calibrationPin<0&&!otaActive?1u:0u,
    calibrationConfirmed?1u:0u,armed?1u:0u,SIMULATION_MODE?1u:0u,otaActive?1u:0u,
    PAN.gpio,TILT.gpio,pan,tilt,calibrationPin>=0?1u:0u,lastTestAxis,lastTestUs,lastTestResult);
  reply(out);
}

bool otaCommand(const char* line) {
  if(!strcmp(line,"DIAG")){diagnostic();return true;}
  if(calibrationCommand(line))return true;
  if (!strcmp(line,"SOFT_VERSION")) { char s[48]; snprintf(s,sizeof(s),"OK SOFT_VERSION %u",softVersion); reply(s); return true; }
  if (!strncmp(line,"SOFT_UPDATE ",12)) {
    if(armed || otaActive || calibrationPin>=0) { reply("ERR SOFT_DISARM_REQUIRED"); return true; }
    unsigned version=0; char digest[33]={}; char extra;
    if(sscanf(line+12,"%u %32s %c",&version,digest,&extra)!=2 || version!=3 || version<=softVersion) { reply("ERR SOFT_VERSION"); return true; }
    MD5Builder md; md.begin(); md.add("3:PTZ_DIAGNOSTICS_V3"); md.calculate();
    if(!md.toString().equalsIgnoreCase(digest)) { reply("ERR SOFT_MD5"); return true; }
    if(!softPrefs.begin("dock-soft",false)) { reply("ERR SOFT_STORAGE"); return true; }
    size_t written=softPrefs.putUInt("version",version); softPrefs.end();
    if(written!=sizeof(unsigned)) { reply("ERR SOFT_WRITE"); return true; }
    softVersion=version; reply("OK SOFT_MD5_WRITE"); return true;
  }
  if (!strcmp(line,"VERSION")) { reply("VERSION 16 USB_OTA"); return true; }
  if (!strcmp(line,"SOFT_INFO")) { reply(softVersion>=3?"OK SOFT V3 PTZ_DIAGNOSTICS_V3":softVersion>=2?"OK SOFT V2 PTZ_DIAGNOSTICS":"OK SOFT V1 BASE"); return true; }
  if (!strcmp(line,"OTA_ABORT")) { if(otaActive) otaAbort(); reply("OK OTA_ABORT"); return true; }
  if (!strncmp(line,"OTA_BEGIN ",10)) {
    if(otaActive || armed || calibrationPin>=0) { reply("ERR OTA_DISARM_REQUIRED"); return true; }
    unsigned long size=0; char md5[33]={}; char extra;
    const esp_partition_t* slot=esp_ota_get_next_update_partition(nullptr);
    if(sscanf(line+10,"%lu %32s %c",&size,md5,&extra)!=2 || strlen(md5)!=32 || !size || !slot || size>slot->size) { reply("ERR OTA_ARGUMENT"); return true; }
    for(unsigned i=0;i<32;i++) if(hexDigit(md5[i])<0) { reply("ERR OTA_HASH"); return true; }
    releaseOutputs();
    if(!Update.begin(size,U_FLASH) || !Update.setMD5(md5)) { Update.abort(); reply("ERR OTA_BEGIN"); return true; }
    otaActive=true; otaRemaining=size; otaLast=millis(); reply("OK OTA_BEGIN"); return true;
  }
  if(!otaActive) return false;
  if(!strncmp(line,"OTA_DATA ",9)) {
    size_t n=strlen(line+9); uint8_t data[48];
    if(!n || n%2 || n/2>sizeof(data) || n/2>otaRemaining) { otaAbort(); reply("ERR OTA_DATA"); return true; }
    for(size_t i=0;i<n/2;i++) { int a=hexDigit(line[9+2*i]),b=hexDigit(line[10+2*i]); if(a<0||b<0){otaAbort();reply("ERR OTA_HEX");return true;} data[i]=(a<<4)|b; }
    if(Update.write(data,n/2)!=n/2){otaAbort();reply("ERR OTA_WRITE");return true;}
    otaRemaining-=n/2; otaLast=millis(); reply("OK OTA_DATA"); return true;
  }
  if(!strcmp(line,"OTA_END")) {
    if(otaRemaining || !Update.end(false)){otaAbort();reply("ERR OTA_END");return true;}
    otaActive = false;
    if (midiReply) {
      sendMidi("OK OTA_END");
      const uint32_t started = millis();
      while (millis() - started < 250) {
        serviceMidiTx();
        delay(1);
      }
    } else {
      dockSerial.println("OK OTA_END");
      dockSerial.flush();
      delay(250);
    }
    ESP.restart();
    return true;
  }
  reply("ERR OTA_BUSY"); return true;
}

void serviceMidi() {
  static char line[LINE_CAPACITY]; static unsigned len=0; static int state=0;
  midiEventPacket_t p;
  for(unsigned budget=0;budget<64 && dockMidi.readPacket(&p);++budget){
    unsigned cin=p.header&15; if(cin<4||cin>7)continue;
    unsigned count=cin==4?3:cin-4;
    uint8_t b[]={p.byte1,p.byte2,p.byte3};
    for(unsigned i=0;i<count;++i){
      uint8_t c=b[i];
      if(c==0xf0){state=1;len=0;continue;}
      if(state==1){state=c==0x7d?2:0;continue;}
      if(state!=2)continue;
      if(c==0xf7){line[len]=0;state=0;midiReply=true; ++receivedMidi; Command cmd;
        if(otaCommand(line)){} else if(parseCommand(line,cmd))handleCommand(cmd);else reply("ERR SYNTAX");
        midiReply=false;
      }else if(c>=32&&c<=126&&len<sizeof(line)-1)line[len++]=c;else state=0;
    }
  }
}
void serviceRx() {
  unsigned budget = SERIAL_RX_BUDGET;
  while (budget-- && dockSerial.available() > 0) {
    const int incoming = dockSerial.read();
    if (incoming < 0) break;
    const char ch = static_cast<char>(incoming);
    if (ch == '\r') continue;
    if (ch == '\n') {
      if (discardLine) reply("ERR LINE_TOO_LONG_OR_INVALID");
      else if (rxLength) {
        rxLine[rxLength] = '\0';
        ++receivedCdc;
        Command command;
        if (otaCommand(rxLine)) {}
        else if (parseCommand(rxLine, command)) handleCommand(command);
        else reply("ERR SYNTAX");
      }
      rxLength = 0; discardLine = false;
    } else if (!discardLine) {
      if ((ch < 32 && ch != '\t') || ch > 126 || rxLength >= LINE_CAPACITY - 1)
        discardLine = true;
      else rxLine[rxLength++] = ch;
    }
  }
}

void serviceMotion() {
  if (!armed) return;
  const uint32_t now = micros(), elapsed = now - lastUpdateUs;
  if (elapsed < UPDATE_US) return;
  lastUpdateUs = now;
  double dt = elapsed / 1000000.0;
  if (dt > 0.1) {
    // Apres une longue pause, pas de rattrapage brutal de la trajectoire.
    pending = false; requestStop(); dt = UPDATE_US / 1000000.0;
    reply("ERR TIMING_DELAY_BRAKING");
  }
  panAxis.tick(dt); tiltAxis.tick(dt);
  if (!writeAxes()) return;
  if (pending && !panAxis.moving() && !tiltAxis.moving()) {
    const Command next = pendingMove; pending = false;
    if (!beginMove(next)) reply("ERR PROFILE");
  }
}

void setup() {
  if(softPrefs.begin("dock-soft",true)){softVersion=softPrefs.getUInt("version",1);softPrefs.end();}
  // USB is started explicitly, not by Arduino app_main.
  delay(1500);
  USB.usbAttributes(0x80);
  USB.usbPower(500);
  dockSerial.begin(SERIAL_BAUD);
  dockMidi.begin();
  USB.begin();
  loadCalibration();
  configured = configurationValid();
  panAxis.reset(PAN.initialDeg); tiltAxis.reset(TILT.initialDeg);
  // Aucun ledcAttach et aucune impulsion servo au demarrage.
  reply(SIMULATION_MODE ? "DOCK_S21FE 2 TILT_PLATEAU SERIAL_ONLY SIMULATION_NO_PWM" : "DOCK_S21FE 2 TILT_PLATEAU SERIAL_ONLY NO_POSITION_FEEDBACK");
  status();
}

void loop() {
  if(calibrationPin>=0 && millis()-calibrationStarted>=CAL_TEST_MS)stopCalibrationPulse();

  if(otaActive && millis()-otaLast>15000) { otaAbort(); reply("ERR OTA_TIMEOUT"); }
  serviceMotion();
  serviceRx();
  serviceMidi();
  serviceMidiTx();
  serviceMotion();
  serviceTx();
}
