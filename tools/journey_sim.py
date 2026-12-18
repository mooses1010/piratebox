"""Simulated journeys for the trip tests: a known truth plus errors that behave
like the real ones (slowly wandering, not independent from reading to reading).
Not used on the box. Positions are around 0 N 20 W, in the sea."""
import math
import random

import piratebox_gnss as gnss


class Wander:
    """A slowly changing error: standard deviation `sd`, memory `tau` seconds."""
    def __init__(self, rng, sd, tau):
        self.rng, self.sd, self.tau, self.v = rng, sd, tau, rng.gauss(0, sd)

    def step(self, dt):
        k = math.exp(-dt / self.tau)
        self.v = self.v * k + self.rng.gauss(0, self.sd * math.sqrt(1 - k * k))
        return self.v


class Journey:
    """go(seconds, speed, grade) drives on; each call of it yields (t, message-like fix, used, pressure)."""
    def __init__(self, seed=1, pos_sd=4.0, alt_sd=7.0, speed_sd=0.15, weather_hpa_h=0.6, t=1000.0, alt=120.0, err=4.0, baro=True):
        r = self.rng = random.Random(seed)
        self.n, self.e, self.h = Wander(r, pos_sd, 90), Wander(r, pos_sd, 90), Wander(r, alt_sd, 150)
        self.speed_sd, self.weather, self.t, self.alt, self.err, self.baro = speed_sd, weather_hpa_h, t, alt, err, baro
        self.x = self.y = self.speed = self.dist = self.up = self.down = self.moving = 0.0
        self.heading, self.t0, self.pressure = 60.0, t, None

    def go(self, seconds, speed=0.0, grade=0.0, accel=1.5, bend=0.0, bad=None, dt=2.0):
        end = self.t + seconds
        while self.t < end:
            self.t += dt
            self.speed += max(-accel * dt, min(accel * dt, speed - self.speed))
            self.heading += bend * dt
            go = self.speed * dt
            self.x += go * math.sin(math.radians(self.heading))
            self.y += go * math.cos(math.radians(self.heading))
            self.dist += go
            rise = go * grade
            self.alt, self.up, self.down = self.alt + rise, self.up + max(0, rise), self.down + max(0, -rise)
            self.moving += dt if self.speed > 0.5 else 0
            if self.baro and (self.pressure is None or self.t - self.pressure[1] >= 10):
                hpa = 1013.25 * (1 - self.alt / 44330.8) ** (1 / 0.190263) - self.weather * (self.t - self.t0) / 3600
                self.pressure = (hpa + self.rng.gauss(0, 0.03), self.t)
            n, e, h = self.y + self.n.step(dt), self.x + self.e.step(dt), self.alt + self.h.step(dt)
            fix = {"lat": n / 111195, "lon": -20 + e / 111195, "dim": 3, "quality": 1, "hdop": 1.1, "vdop": 1.6, "pdop": 1.9,
                   "err_h_m": self.err, "err_v_m": 8.0, "alt_m": h, "course_deg": self.heading % 360,
                   "speed_ms": abs(self.speed + self.rng.gauss(0, self.speed_sd))}
            yield self.t, (None if bad == "lost" else {**fix, **(bad or {})}), 12, self.pressure


def run(odometer, *legs):
    """Feeds every leg to the odometer; returns the summed steps."""
    total = dict.fromkeys(("dist", "up", "down", "moving_s", "stopped_s"), 0.0)
    top = 0.0
    for leg in legs:
        for t, fix, used, pressure in leg:
            s = odometer.update(fix, used, t, pressure)
            for k in total:
                total[k] += getattr(s, k)
            top = max(top, s.top_ms or 0)
    return {**total, "top": top}
