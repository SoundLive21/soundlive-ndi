#pragma once
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>

namespace DockMotion {
inline bool finiteNumber(double value) { return isfinite(value); }
inline double clamp(double value, double lo, double hi) {
  return value < lo ? lo : (value > hi ? hi : value);
}
inline double larger(double a, double b) { return a > b ? a : b; }

// Quintique repos -> repos : position, vitesse et acceleration continues.
// Les plafonds vitesse/acceleration/jerk dimensionnent les trajets normaux.
// STOP ralentit la phase avec une autre quintique : raccord C2 sans saut.
// Son freinage est doux et de jerk fini, sans garantie du plafond de jerk
// normal. Aucune position reelle n'est mesuree ici.
class AxisProfile {
 public:
  AxisProfile() { reset(0.0); }
  void reset(double position) {
    position_ = origin_ = target_ = position;
    distance_ = 0.0; duration_ = 1.0; phase_ = 0.0;
    velocity_ = acceleration_ = 0.0;
    moving_ = braking_ = false;
    brakeElapsed_ = brakeDuration_ = brakeStart_ = 0.0;
  }
  bool start(double target, double speed, double accel, double jerk) {
    if (moving_ || !finiteNumber(target) || !finiteNumber(speed) ||
        !finiteNumber(accel) || !finiteNumber(jerk) ||
        speed <= 0.0 || accel <= 0.0 || jerk <= 0.0) return false;
    const double d = fabs(target - position_);
    if (!finiteNumber(d)) return false;
    double seconds = larger(0.08, 1.875 * d / speed);
    seconds = larger(seconds, sqrt(5.773502691896258 * d / accel));
    seconds = larger(seconds, cbrt(60.0 * d / jerk));
    if (!finiteNumber(seconds)) return false;
    origin_ = position_; target_ = target; distance_ = target - origin_;
    duration_ = seconds; phase_ = 0.0;
    velocity_ = acceleration_ = 0.0;
    braking_ = false; moving_ = d > 1e-10;
    if (!moving_) position_ = target_;
    return true;
  }
  void stop(double seconds) {
    if (!moving_ || braking_) return;
    if (phase_ == 0.0) { reset(position_); return; }
    // L'integrale de la vitesse de phase de freinage vaut Tfrein/(2*T).
    // Limiter Tfrein evite de depasser l'ancienne cible meme pres de la fin.
    const double available = 2.0 * (1.0 - phase_) * duration_;
    brakeDuration_ = seconds < available ? seconds : available;
    if (!finiteNumber(brakeDuration_) || brakeDuration_ <= 0.0) return;
    brakeElapsed_ = 0.0; brakeStart_ = phase_; braking_ = true;
  }
  void tick(double dt) {
    if (!moving_ || !finiteNumber(dt) || dt <= 0.0) return;
    double phaseRate = 1.0 / duration_, phaseAccel = 0.0;
    bool done = false;
    if (braking_) {
      brakeElapsed_ += dt;
      const double u = clamp(brakeElapsed_ / brakeDuration_, 0.0, 1.0);
      const double u2 = u * u, u3 = u2 * u;
      const double integral = u - 2.5 * u3 * u + 3.0 * u3 * u2 - u3 * u3;
      phase_ = clamp(brakeStart_ + brakeDuration_ * integral / duration_, 0.0, 1.0);
      phaseRate *= 1.0 - smooth(u);
      phaseAccel = -slope(u) / (duration_ * brakeDuration_);
      done = u >= 1.0;
    } else {
      phase_ = clamp(phase_ + dt / duration_, 0.0, 1.0);
      done = phase_ >= 1.0;
    }
    position_ = origin_ + distance_ * smooth(phase_);
    velocity_ = distance_ * slope(phase_) * phaseRate;
    acceleration_ = distance_ * (curvature(phase_) * phaseRate * phaseRate +
                                     slope(phase_) * phaseAccel);
    if (done) {
      if (!braking_) position_ = target_;
      target_ = position_; moving_ = braking_ = false;
      velocity_ = acceleration_ = 0.0;
    }
  }
  double position() const { return position_; }
  double velocity() const { return velocity_; }
  double acceleration() const { return acceleration_; }
  double target() const { return target_; }
  bool moving() const { return moving_; }
  bool braking() const { return braking_; }
 private:
  static double smooth(double u) {
    return clamp(u * u * u * (10.0 + u * (-15.0 + 6.0 * u)), 0.0, 1.0);
  }
  static double slope(double u) {
    return 30.0 * u * u * (1.0 - u) * (1.0 - u);
  }
  static double curvature(double u) { return 60.0 * u * (1.0 - u) * (1.0 - 2.0 * u); }
  double position_, origin_, target_, distance_, duration_, phase_;
  double velocity_, acceleration_, brakeElapsed_, brakeDuration_, brakeStart_;
  bool moving_, braking_;
};

enum class CommandKind { Invalid, Move, Status, Stop, Home, Arm, Disarm, Help };
struct Command {
  CommandKind kind = CommandKind::Invalid;
  double pan = 0.0, tilt = 0.0, panSpeed = 0.0, tiltSpeed = 0.0;
};

inline char* nextToken(char*& cursor) {
  while (*cursor == ' ' || *cursor == '\t') ++cursor;
  if (!*cursor) return nullptr;
  char* start = cursor;
  while (*cursor && *cursor != ' ' && *cursor != '\t') ++cursor;
  if (*cursor) *cursor++ = '\0';
  return start;
}
inline bool parseNumber(const char* token, double& value) {
  if (!token || !*token) return false;
  char* end = nullptr; errno = 0;
  const double parsed = strtod(token, &end);
  if (errno == ERANGE || !end || *end || !finiteNumber(parsed)) return false;
  value = parsed; return true;
}
// Modifie seulement le tampon d'entree ; resultat reste intact si erreur.
inline bool parseCommand(char* line, Command& result) {
  char* cursor = line;
  const char* name = nextToken(cursor);
  if (!name) return false;
  Command candidate;
  if (!strcmp(name, "MOVE")) {
    candidate.kind = CommandKind::Move;
    if (!parseNumber(nextToken(cursor), candidate.pan) ||
        !parseNumber(nextToken(cursor), candidate.tilt) ||
        !parseNumber(nextToken(cursor), candidate.panSpeed) ||
        !parseNumber(nextToken(cursor), candidate.tiltSpeed)) return false;
  } else if (!strcmp(name, "STATUS")) candidate.kind = CommandKind::Status;
  else if (!strcmp(name, "STOP")) candidate.kind = CommandKind::Stop;
  else if (!strcmp(name, "HOME")) candidate.kind = CommandKind::Home;
  else if (!strcmp(name, "ARM")) candidate.kind = CommandKind::Arm;
  else if (!strcmp(name, "DISARM")) candidate.kind = CommandKind::Disarm;
  else if (!strcmp(name, "HELP")) candidate.kind = CommandKind::Help;
  else return false;
  if (nextToken(cursor)) return false;
  result = candidate; return true;
}
inline bool validMove(const Command& c, double panMin, double panMax,
                      double tiltMin, double tiltMax,
                      double maxPanSpeed, double maxTiltSpeed) {
  return c.kind == CommandKind::Move && finiteNumber(c.pan) && finiteNumber(c.tilt) &&
    finiteNumber(c.panSpeed) && finiteNumber(c.tiltSpeed) &&
    c.pan >= panMin && c.pan <= panMax && c.tilt >= tiltMin && c.tilt <= tiltMax &&
    c.panSpeed >= 0.1 && c.panSpeed <= maxPanSpeed &&
    c.tiltSpeed >= 0.1 && c.tiltSpeed <= maxTiltSpeed;
}
} // namespace DockMotion
