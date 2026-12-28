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

// Rampe de vitesse cubique, palier puis rampe symetrique : une longue course
// n'allonge plus la montee en vitesse. Position, vitesse et acceleration
// continues et plafonds de vitesse/acceleration/jerk conserves en trajet normal.
// STOP garde le freinage doux existant (raccord C2, freinage non borne en jerk).
// Aucune position reelle n'est mesuree ici.
class AxisProfile {
 public:
  AxisProfile() { reset(0.0); }
  void reset(double position) {
    position_ = origin_ = target_ = position;
    distance_ = 0.0; duration_ = 1.0; time_ = 0.0;
    ramp_ = 0.04; cruise_ = peak_ = 0.0;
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
    if (d <= 1e-10) { reset(target); return true; }
    // Une rampe dure T : max |a|=1.5*v/T, max |j|=6*v/T^2.
    // Les deux rampes parcourent ensemble v*T. Pour un trajet court,
    // reduire le pic de vitesse par dichotomie plutot que depasser la cible.
    double v = speed, t = rampTime(v, accel, jerk);
    if (!finiteNumber(t)) return false;
    if (v * t > d) {
      double lo = 0.0, hi = v;
      for (int i = 0; i < 56; ++i) {
        const double mid = lo + (hi - lo) * 0.5;
        if (mid * rampTime(mid, accel, jerk) <= d) lo = mid;
        else hi = mid;
      }
      v = lo; t = rampTime(v, accel, jerk);
    }
    if (v <= 0.0 || !finiteNumber(t)) return false;
    const double cruise = larger(0.0, (d - v * t) / v);
    const double duration = 2.0 * t + cruise;
    if (!finiteNumber(duration)) return false;
    origin_ = position_; target_ = target; distance_ = target - origin_;
    ramp_ = t; peak_ = v; cruise_ = cruise; duration_ = duration; time_ = 0.0;
    velocity_ = acceleration_ = 0.0;
    braking_ = false; moving_ = true;
    return true;
  }
  void stop(double seconds) {
    if (!moving_ || braking_) return;
    if (time_ == 0.0) { reset(position_); return; }
    const double available = 2.0 * (duration_ - time_);
    brakeDuration_ = seconds < available ? seconds : available;
    if (!finiteNumber(brakeDuration_) || brakeDuration_ <= 0.0) return;
    brakeElapsed_ = 0.0; brakeStart_ = time_; braking_ = true;
  }
  void tick(double dt) {
    if (!moving_ || !finiteNumber(dt) || dt <= 0.0) return;
    double rate = 1.0, rateAccel = 0.0;
    bool done = false;
    if (braking_) {
      brakeElapsed_ += dt;
      const double u = clamp(brakeElapsed_ / brakeDuration_, 0.0, 1.0);
      const double u2 = u * u, u3 = u2 * u;
      const double integral = u - 2.5 * u3 * u + 3.0 * u3 * u2 - u3 * u3;
      time_ = clamp(brakeStart_ + brakeDuration_ * integral, 0.0, duration_);
      rate = 1.0 - smooth(u);
      rateAccel = -slope(u) / brakeDuration_;
      done = u >= 1.0;
    } else {
      time_ = clamp(time_ + dt, 0.0, duration_);
      done = time_ >= duration_;
    }
    double position, speed, accel;
    if (time_ < ramp_) {
      const double u = time_ / ramp_;
      position = peak_ * ramp_ * rampIntegral(u);
      speed = peak_ * rampSpeed(u);
      accel = (peak_ / ramp_) * rampSlope(u);
    } else if (time_ < ramp_ + cruise_) {
      position = peak_ * (0.5 * ramp_ + time_ - ramp_);
      speed = peak_; accel = 0.0;
    } else {
      const double u = clamp((duration_ - time_) / ramp_, 0.0, 1.0);
      position = fabs(distance_) - peak_ * ramp_ * rampIntegral(u);
      speed = peak_ * rampSpeed(u);
      accel = -(peak_ / ramp_) * rampSlope(u);
    }
    const double sign = distance_ < 0.0 ? -1.0 : 1.0;
    position_ = origin_ + sign * clamp(position, 0.0, fabs(distance_));
    velocity_ = sign * speed * rate;
    acceleration_ = sign * (accel * rate * rate + speed * rateAccel);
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
  static double rampTime(double speed, double accel, double jerk) {
    return larger(0.04, larger(1.5 * speed / accel, sqrt(6.0 * speed / jerk)));
  }
  static double rampIntegral(double u) { return u * u * u * (1.0 - 0.5 * u); }
  static double rampSpeed(double u) { return u * u * (3.0 - 2.0 * u); }
  static double rampSlope(double u) { return 6.0 * u * (1.0 - u); }
  static double smooth(double u) {
    return clamp(u * u * u * (10.0 + u * (-15.0 + 6.0 * u)), 0.0, 1.0);
  }
  static double slope(double u) { return 30.0 * u * u * (1.0 - u) * (1.0 - u); }
  double position_, origin_, target_, distance_, duration_, time_, ramp_, cruise_, peak_;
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
