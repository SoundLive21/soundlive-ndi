package fr.soundlive.camera;
import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

final class DockDiagnostic {
 private final Map<String,String> values;
 private DockDiagnostic(Map<String,String> values){this.values=values;}
 static DockDiagnostic parse(String line)throws IOException{
  if(line==null||!line.startsWith("OK DIAG "))throw new IOException("DIAG non reconnu : "+line);
  Map<String,String> values=new HashMap<>();
  for(String token:line.substring(8).split(" ")){
   String[] kv=token.split("=",-1);
   if(kv.length!=2||kv[0].isEmpty()||kv[1].isEmpty()||values.put(kv[0],kv[1])!=null)throw new IOException("DIAG incomplet ou ambigu");
  }
  DockDiagnostic d=new DockDiagnostic(values);
  for(String k:new String[]{"uptime_ms","rx_cdc","rx_midi","replies","tx_dropped","pan_gpio","tilt_gpio","pan_us","tilt_us","last_us"})d.number(k);
  for(String k:new String[]{"ready","calibrated","armed","simulation","ota","test"})if(d.number(k)>1)throw new IOException("DIAG invalide : "+k);
  if(!"NONE".equals(values.get("feedback"))||!java.util.Arrays.asList("PAN","TILT","NONE").contains(values.get("last_axis"))
   ||!java.util.Arrays.asList("NONE","OK","ATTACH_ERROR","WRITE_ERROR").contains(values.get("last_result")))throw new IOException("DIAG état invalide");
  return d;
 }
 long number(String key)throws IOException{
  String v=values.get(key);if(v==null||!v.matches("[0-9]+"))throw new IOException("DIAG champ invalide : "+key);
  try{return Long.parseLong(v);}catch(NumberFormatException e){throw new IOException("DIAG valeur invalide : "+key,e);}
 }
 private boolean on(String key)throws IOException{return number(key)==1;}
 String summary()throws IOException{
  String state=on("simulation")?"SIMULATION — aucun PWM":on("ota")?"MISE À JOUR":on("test")?"ESSAI DE CALIBRATION":on("armed")?"ARMÉ":on("ready")?"PRÊT À ARMER — alignement manuel requis":!on("calibrated")?"NON PRÊT — calibration requise":"NON PRÊT";
  return "ÉTAT ESP32 : "+state+
   "\nCalibration : "+(on("calibrated")?"enregistrée":"absente")+
   "\nDepuis démarrage : "+number("uptime_ms")/1000+" s"+
   "\nESP32 · reçues CDC : "+number("rx_cdc")+" · MIDI : "+number("rx_midi")+
   "\nRéponses générées : "+number("replies")+" · pertes file CDC : "+number("tx_dropped")+
   "\n\n"+axis("PAN","pan")+"\n"+axis("TILT","tilt")+
   "\nDernier essai PWM : "+("NONE".equals(values.get("last_axis"))?"aucun":values.get("last_axis")+" · "+number("last_us")+" µs · "+("OK".equals(values.get("last_result"))?"PWM accepté":values.get("last_result")))+
   "\nRetour de position / présence des servos : non disponible (MG995).";
 }
 private String axis(String name,String prefix)throws IOException{
  long us=number(prefix+"_us");
  return name+" — GPIO"+number(prefix+"_gpio")+" : "+(us==0?"PWM inactif":"PWM configuré "+us+" µs")+" · servo non vérifiable";
 }
}
