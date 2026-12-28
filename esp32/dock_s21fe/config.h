#pragma once
#include <stdint.h>

namespace DockConfig {
// Paire cible : 2 x MG995 metal, version POSITION 180 degres PWM.
// Verifier le lot reel : les copies ne garantissent pas la meme calibration.
// Ne passer a true qu'apres verification des servos, de leur tension,
// des GPIO de LA carte et de toutes les impulsions/limites ci-dessous.
constexpr bool CALIBRATION_CONFIRMED = false;
// Test sur table sans servos : autorise uniquement les trajectoires virtuelles.
// Aucun GPIO PWM n'est configure en mode simulation, meme apres ARM.
constexpr bool SIMULATION_MODE = false;
constexpr uint32_t SERIAL_BAUD = 115200;
constexpr uint32_t PWM_HZ = 50;       // Nominal a confirmer avec les servos recus.
constexpr uint8_t PWM_BITS = 14;       // ESP32-S3 : LEDC accepte au maximum 14.
constexpr uint32_t UPDATE_US = 10000; // Calcul de consigne, pas frequence PWM.
constexpr double BRAKE_SECONDS = 0.6;
constexpr unsigned SERIAL_RX_BUDGET = 64;
constexpr unsigned SERIAL_TX_BUDGET = 64;
constexpr unsigned LINE_CAPACITY = 128;

struct AxisConfig {
  int gpio;
  double minDeg, maxDeg;
  double pulseAtMinUs, pulseAtMaxUs;
  double initialDeg, homeDeg;
  double defaultSpeed, maxSpeed; // degres/seconde : valeurs de consigne.
  double maxAccel, maxJerk;     // degres/s2 et degres/s3, trajets normaux.
};

// Verifier que GPIO4 (PAN) et GPIO5 (TILT) sont exposes et libres sur la carte.
// Impulsions=0 et CALIBRATION_CONFIRMED=false gardent le montage
// NON CONFIGURE. Mesurer les impulsions correspondant aux angles reels :
// aucune plage universelle500..2500us n'est supposee pour ce lot de MG995.
// Sens, zero, montage du palonnier et limites doivent etre verifies sans tel.
// Les impulsions associees aux angles min/max peuvent etre decroissantes.
constexpr AxisConfig PAN_DEFAULT = {
   4, -90.0, 90.0, 0.0, 0.0, 0.0, 0.0, 15.0, 60.0, 90.0, 360.0
};
constexpr AxisConfig TILT_DEFAULT = {
   5, 0.0, 60.0, 0.0, 0.0, 30.0, 30.0, 10.0, 45.0, 60.0, 240.0
};
} // namespace DockConfig
