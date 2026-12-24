#!/usr/bin/env python3
"""Sizing and loss budget for a 12 V / 20 W solar street light.

Both converters are run by one PIC16F1769 (see DESIGN.md).

Run: python3 calc.py
All component values match DESIGN.md. Loss models are first-order
estimates; confirm on the bench with a power analyzer.
"""
from math import sqrt

# ---------------------------------------------------------------- inputs
LED_N_SERIES = 12          # 3535 high-power LEDs, one string
LED_VF = 2.95              # V per LED at ~0.56 A, 25 C (check datasheet bin)
P_LED = 20.0               # W target

BAT_V_NOM = 12.8           # LiFePO4 4S nominal
BAT_V_MIN = 11.2           # low-voltage disconnect (2.8 V/cell)
BAT_V_MAX = 14.4           # end of charge (3.6 V/cell)
BAT_AH = 30.0

# Night profile: (hours, fraction of full power)
PROFILE = [(4, 1.0), (2, 0.5), (6, 0.3)]
STANDBY_W = 0.13           # MCU + controllers, 24 h
PSH = 4.0                  # peak sun hours, worst month (site dependent)
PANEL_DERATE = 0.80        # temperature, dust, mismatch, wiring
BAT_ROUNDTRIP = 0.96       # LiFePO4 energy round trip at 0.2 C
DOD = 0.90


def boost_losses(vin, pout, vled, f=200e3, L=68e-6):
    """Asynchronous boost LED driver (controller + NMOS + Schottky)."""
    iled = pout / vled
    vd = 0.42                       # Schottky Vf at ~0.56 A
    vout = vled + 0.1 + vd          # sense drop + diode
    d = 1 - vin / vout
    # iterate input current with efficiency
    eff = 0.95
    for _ in range(20):
        iin = pout / eff / vin
        di = vin * d / (f * L)
        irms_l = sqrt(iin**2 + di**2 / 12)
        irms_q = iin * sqrt(d)
        loss = {
            "inductor DCR (35 mOhm)": irms_l**2 * 0.035,
            "inductor core": 0.08,
            "MOSFET conduction (14 mOhm hot)": irms_q**2 * 0.014,
            "MOSFET switching (tr+tf=20 ns)": 0.5 * vout * iin * 20e-9 * f,
            "MOSFET Coss (300 pF)": 0.5 * 300e-12 * vout**2 * f,
            "gate drive (25 nC, 10 V)": 25e-9 * 10 * f,
            "Schottky diode": vd * iled,
            "LED sense resistor (0.1 Ohm, low side)": iled**2 * 0.100,
            "switch sense resistor (50 mOhm)": irms_q**2 * 0.050,
            "LED disconnect FET (20 mOhm)": iled**2 * 0.020,
            "low-side gate driver quiescent": 0.010,
            "PIC + 5 V LDO (5 mA from battery)": 0.005 * vin,
            "caps ESR + PCB copper": 0.035,
        }
        ptot = sum(loss.values())
        eff = pout / (pout + ptot)
    return eff, loss, d, iin, di, iled


def buck_losses(vin, vbat, pin, f=100e3, L=22e-6):
    """Synchronous buck MPPT charger with ideal-diode input."""
    eff = 0.97
    for _ in range(20):
        iout = pin * eff / vbat
        iin = pin / vin
        d = vbat / vin
        di = (vin - vbat) * d / (f * L)
        irms_l = sqrt(iout**2 + di**2 / 12)
        loss = {
            "high-side FET conduction (7 mOhm hot)": iout**2 * d * 0.007,
            "high-side FET switching (tr+tf=20 ns)": 0.5 * vin * iout * 20e-9 * f,
            "low-side FET conduction (7 mOhm hot)": iout**2 * (1 - d) * 0.007,
            "dead-time body diode (2x20 ns)": 2 * 20e-9 * f * 0.8 * iout,
            "inductor DCR (12 mOhm)": irms_l**2 * 0.012,
            "inductor core": 0.12,
            "gate drive (2x30 nC, 10 V)": 2 * 30e-9 * 10 * f,
            "charge sense shunt (2 mOhm)": iout**2 * 0.002,
            "ideal-diode FET (4 mOhm)": iin**2 * 0.004,
            "PIC + 5 V/10 V rails + gate driver": 0.10,
            "caps ESR + PCB copper": 0.05,
        }
        ptot = sum(loss.values())
        eff = (pin - ptot) / pin
    return eff, loss, d, iout, di


def show(title, loss, pout_or_pin, eff):
    print(f"\n{title}")
    for k, v in loss.items():
        print(f"  {k:<40s} {v*1000:7.1f} mW")
    print(f"  {'TOTAL':<40s} {sum(loss.values())*1000:7.1f} mW")
    print(f"  efficiency {eff*100:.2f} %")


vled = LED_N_SERIES * LED_VF
print("=" * 64)
print("LED STRING")
print(f"  {LED_N_SERIES}S1P, Vled = {vled:.1f} V, Iled = {P_LED/vled*1000:.0f} mA")
print(f"  Low-side sense 0.1 Ohm -> {P_LED/vled*100:.1f} mV, amplified x20 by PIC op-amp")

print("=" * 64)
print("LED DRIVER (boost), 20 W out")
for vin in (BAT_V_MIN, BAT_V_NOM, 13.3, BAT_V_MAX):
    eff, loss, d, iin, di, iled = boost_losses(vin, P_LED, vled)
    print(f"  Vin {vin:5.1f} V  D={d:.3f}  Iin={iin:.2f} A  dI={di:.2f} A  "
          f"Ipk={iin+di/2:.2f} A  eff={eff*100:.2f} %")
eff, loss, *_ = boost_losses(BAT_V_NOM, P_LED, vled)
show("  Loss breakdown at 12.8 V in, 20 W out", loss, P_LED, eff)
print("\n  Dimmed operation (DAC reference lowered, 12.8 V in):")
for frac in (0.5, 0.3):
    e, *_ = boost_losses(BAT_V_NOM, P_LED * frac, vled * (0.97 if frac < 1 else 1))
    print(f"    {frac*100:3.0f} %  ({P_LED*frac:4.1f} W)  eff={e*100:.2f} %")

print("=" * 64)
print("MPPT CHARGER (sync buck), 80 W panel, Vmp 18 V")
for pin, vin in ((80, 18.0), (80, 15.8), (40, 18.0), (16, 18.0)):
    eff, loss, d, iout, di = buck_losses(vin, 13.6, pin)
    print(f"  Pin {pin:3d} W  Vin {vin:4.1f} V  D={d:.3f}  Ichg={iout:.2f} A  "
          f"dI={di:.2f} A  eff={eff*100:.2f} %")
eff_c, loss, *_ = buck_losses(18.0, 13.6, 80)
show("  Loss breakdown at 80 W, 18 V -> 13.6 V", loss, 80, eff_c)

print("=" * 64)
print("ENERGY BUDGET")
e_led = sum(h * f * P_LED for h, f in PROFILE)
eff_drv = boost_losses(BAT_V_NOM, P_LED * 0.6, vled)[0]
e_bat = e_led / eff_drv + STANDBY_W * 24
hours = sum(h for h, _ in PROFILE)
print(f"  Night profile {PROFILE} -> {hours} h, LED energy {e_led:.0f} Wh")
print(f"  Battery draw per night incl. standby: {e_bat:.0f} Wh")
usable = BAT_V_NOM * BAT_AH * DOD
print(f"  Battery {BAT_V_NOM} V {BAT_AH:.0f} Ah, usable {usable:.0f} Wh "
      f"-> autonomy {usable/e_bat:.2f} nights")
need_in = e_bat / (0.97 * BAT_ROUNDTRIP)
print(f"  Energy needed at battery charger input: {need_in:.0f} Wh/day")
p_min = need_in / (PSH * PANEL_DERATE)
print(f"  Minimum panel at {PSH} PSH, derate {PANEL_DERATE}: {p_min:.0f} W")
for p in (60, 80):
    harvest = p * PSH * PANEL_DERATE * 0.97 * BAT_ROUNDTRIP
    surplus = harvest - e_bat
    print(f"  {p} W panel: {harvest:.0f} Wh/day stored, surplus {surplus:.0f} Wh"
          f" -> refill 2 empty nights in {2*e_bat/surplus:.1f} days")

print("=" * 64)
print("CHAIN EFFICIENCY")
eff_drv_full = boost_losses(BAT_V_NOM, P_LED, vled)[0]
mppt_track = 0.99
print(f"  Battery -> LED (driver)           {eff_drv_full*100:.1f} %")
print(f"  Panel -> battery (MPPT x buck)    {mppt_track*eff_c*100:.1f} %")
print(f"  Panel -> LED incl. battery cycle  "
      f"{mppt_track*eff_c*BAT_ROUNDTRIP*eff_drv_full*100:.1f} %")

print("=" * 64)
print("BOOST CONTROL LOOP (peak current mode, PIC comparator + PRG)")
L, f, rsw = 68e-6, 200e3, 0.050
iled = P_LED / vled
vout = vled + 0.1 * iled + 0.42
for vin in (BAT_V_MIN, BAT_V_NOM, BAT_V_MAX):
    d = 1 - vin / vout
    rload = vout / iled
    frhp = (1 - d) ** 2 * rload / (2 * 3.14159 * L)
    down = (vout - vin) / L * rsw / 1e6   # V/us at the sense resistor
    print(f"  Vin {vin:4.1f} V: D={d:.3f}  RHP zero {frhp/1e3:5.1f} kHz  "
          f"sense down-slope {down*1e3:5.1f} mV/us")
d = 1 - BAT_V_MIN / vout
down = (vout - BAT_V_MIN) / L * rsw / 1e6
print(f"  Slope compensation (PRG) >= 0.5 x worst down-slope = {0.5*down*1e3:.1f} mV/us;"
      f" use about {0.75*down*1e3:.0f} mV/us")
frhp_min = (1 - d) ** 2 * (vout / iled) / (2 * 3.14159 * L)
print(f"  Crossover target <= RHP zero / 5 = {frhp_min/5/1e3:.1f} kHz (use 1-2 kHz)")
ipk = P_LED / 0.95 / BAT_V_MIN + BAT_V_MIN * d / (f * L) / 2
print(f"  Peak switch current at 11.2 V: {ipk:.2f} A -> {ipk*rsw*1e3:.0f} mV on 50 mOhm")
print(f"  LED sense: {iled:.3f} A x 0.1 Ohm = {iled*0.1*1e3:.1f} mV; op-amp gain 20 -> "
      f"{iled*0.1*20:.2f} V at full current")

print("=" * 64)
print("CHARGER PWM RESOLUTION (firmware duty control)")
fosc, fsw = 32e6, 100e3
steps = fosc / fsw
print(f"  {fosc/1e6:.0f} MHz / {fsw/1e3:.0f} kHz = {steps:.0f} steps, "
      f"{100/steps:.2f} % duty per step")
vb = 13.6
for d in (0.70, 0.85):
    dv = vb / d - vb / (d + 1 / steps)
    print(f"  at D={d:.2f}: panel voltage step {dv*1e3:.0f} mV")

# ======================================================================
# SC95F8523 VERSION (see SC95F8523.md and kicad/)
# No on-chip comparator, op-amp or DAC; one PWM period shared by all
# channels (32 MHz clock); one FLT input.
# ======================================================================
print("\n" + "#" * 64)
print("SC95F8523 VERSION: one EG2132 half-bridge shared by charger and LED driver, 100 kHz")


# One EG2132 half-bridge (Q3/Q4) and one inductor L2 do both jobs:
# by day a synchronous buck VBUS (panel) -> battery, at night the same
# bridge runs as a synchronous boost battery -> VBUS, which feeds the LED
# string. EG2132 (datasheet V1.1): 1.0/1.5 A drive (0.7/1.0 A minimum),
# internal dead time 150-350 ns (250 typical). With Qgs2+Qgd about 10 nC
# the switching edges come to roughly 25 ns (35 ns at minimum drive).
EDGE = 25e-9
DTIME = 250e-9
F_SW = 100e3
L_SH, DCR_SH = 47e-6, 0.018      # shared inductor: 47 uH, Isat >= 8 A, DCR <= 18 mOhm
RDS_HOT = 0.007                  # Q3/Q4 5 mOhm at 25 C
QG = 30e-9
I_5V_RAIL = 0.0076       # SC95F8523 4.5 mA + 3x INA181 + LM2901 + LM2903 + LM4040 bias, A
I_78L05_Q = 0.0045       # L78L05 quiescent current, A (about 3-6 mA)
I_DRV_Q = 0.0001         # EG2132 quiescent, 100 uA
RAIL = I_5V_RAIL + I_78L05_Q + I_DRV_Q


def led_boost(vin, pout, vled=vled, edge=None, dt=None):
    """Night: Q4 switches, Q3 is the synchronous rectifier, D1 carries the dead time."""
    edge = EDGE if edge is None else edge
    dt = DTIME if dt is None else dt
    iled = pout / vled
    vbus = vled + 0.1 * iled
    d = 1 - vin / vbus
    eff = 0.96
    for _ in range(30):
        iin = pout / eff / vin
        di = vin * d / (F_SW * L_SH)
        irms2 = iin**2 + di**2 / 12
        ival = iin - di / 2
        loss = {
            "L2 copper (18 mOhm)": irms2 * DCR_SH,
            "L2 core": 0.04 + 0.03 * di,
            "Q4 conduction": irms2 * d * RDS_HOT,
            "Q3 conduction": irms2 * (1 - d) * RDS_HOT,
            f"Q4 switching ({edge*1e9:.0f} ns edges)": 0.5 * vbus * iin * edge * F_SW,
            "Coss Q3+Q4+D1 (600 pF)": 0.5 * 600e-12 * vbus**2 * F_SW * (1 if ival > 0 else 0.4),
            f"D1 during 2 x {dt*1e9:.0f} ns dead time": 2 * dt * F_SW * 0.45 * iin,
            "gate drive (2 x 30 nC at battery V)": 2 * QG * vin * F_SW,
            "R12 shunt + F1": irms2 * 0.002 + iin**2 * 0.004,
            "reverse-battery FET Q6 (3 mOhm, 4.2 hot)": iin**2 * 0.0042,
            "LED sense R14 (0.1 Ohm)": iled**2 * 0.100,
            "LED disconnect Q2": iled**2 * 0.020,
            "5 V rail + L78L05 + EG2132": RAIL * vin,
            "caps ESR + PCB copper": 0.03,
        }
        ptot = sum(loss.values())
        eff = pout / (pout + ptot)
    return eff, loss, d, iin, di, ival


def charger_shared(pin, vin=18.0, vbat=13.6, edge=None, dt=None):
    """Day: Q3 switches, Q4 is the synchronous rectifier, D2 carries the dead time."""
    edge = EDGE if edge is None else edge
    dt = DTIME if dt is None else dt
    eff = 0.98
    for _ in range(30):
        iout = pin * eff / vbat
        d = vbat / vin
        di = (vin - vbat) * d / (F_SW * L_SH)
        irms2 = iout**2 + di**2 / 12
        loss = {
            "L2 copper (18 mOhm)": irms2 * DCR_SH,
            "L2 core": 0.06 + 0.04 * di,
            "Q3 conduction": irms2 * d * RDS_HOT,
            "Q4 conduction": irms2 * (1 - d) * RDS_HOT,
            f"Q3 switching ({edge*1e9:.0f} ns edges)": 0.5 * vin * iout * edge * F_SW,
            "Coss Q3+Q4+D1 (600 pF)": 0.5 * 600e-12 * vin**2 * F_SW,
            f"D2 during 2 x {dt*1e9:.0f} ns dead time": 2 * dt * F_SW * 0.45 * iout,
            "gate drive (2 x 30 nC at battery V)": 2 * QG * vbat * F_SW,
            "charge shunt R12 (2 mOhm)": iout**2 * 0.002,
            "reverse-battery FET Q6 (3 mOhm, 4.2 hot)": iout**2 * 0.0042,
            "PV FET Q7 (6 mOhm at 4.5 V, 8.4 hot)": (pin / vin)**2 * 0.0084,
            "5 V rail + L78L05 + EG2132": RAIL * vbat,
            "caps ESR + PCB copper": 0.05,
        }
        ptot = sum(loss.values())
        eff = (pin - ptot) / pin
    return eff, loss, d, iout, di


def night_average(fn):
    pts = [(h, fr) for h, fr in PROFILE]
    out = sum(h * fr * P_LED for h, fr in pts)
    inp = sum(h * fr * P_LED / fn(fr) for h, fr in pts)
    return out / inp, inp


print("\n  LED driver: shared bridge as a synchronous boost, 47 uH, EG2132")
for vin in (BAT_V_MIN, BAT_V_NOM, BAT_V_MAX):
    e, loss, d, iin, di, ival = led_boost(vin, P_LED)
    print(f"    Vin {vin:4.1f} V  D={d:.3f}  Iin={iin:.2f} A  dI={di:.2f} A  "
          f"valley {ival:+.2f} A  eff={e*100:.2f} %")
for frac in (0.5, 0.3):
    e, loss, d, iin, di, ival = led_boost(BAT_V_NOM, P_LED * frac, vled * 0.97)
    print(f"    {frac*100:3.0f} % brightness  eff={e*100:.2f} %  (inductor valley {ival:+.2f} A)")
avg, e_in = night_average(lambda fr: led_boost(BAT_V_NOM, P_LED * fr, vled * (1 if fr == 1 else 0.97))[0])
print(f"    whole night ({PROFILE}): {avg*100:.1f} %, {e_in:.0f} Wh from the battery")
e_led, loss_l, *_ = led_boost(BAT_V_NOM, P_LED)
show("  Loss breakdown, LED driver at 12.8 V, 20 W", loss_l, P_LED, e_led)
e_worst = led_boost(BAT_V_NOM, P_LED, edge=35e-9, dt=350e-9)[0]
print(f"  Worst-case EG2132 (minimum drive, 350 ns dead time): {e_worst*100:.2f} %")

print("\n  Charger: shared bridge as a synchronous buck, 47 uH, EG2132")
for pin in (80, 40, 16):
    e, l, d, iout, di = charger_shared(pin)
    ew = charger_shared(pin, edge=35e-9, dt=350e-9)[0]
    print(f"    {pin:3d} W from the panel: {e*100:.2f} %  (worst case {ew*100:.2f} %, ripple {di:.2f} A)")
eff_c2, loss_c2, *_ = charger_shared(80)
show("  Loss breakdown, charger at 80 W, 18 V -> 13.6 V", loss_c2, 80, eff_c2)
print("  Below about 0.3 A charge current, firmware holds LIN low (asynchronous buck, D2 conducts).")

print("\n  Standby and energy budget")
p_stby = RAIL * BAT_V_NOM
print(f"    always-on draw: {p_stby*1e3:.0f} mW ({p_stby*24:.1f} Wh/day), "
      f"of which L78L05 quiescent {I_78L05_Q*BAT_V_NOM*1e3:.0f} mW")
night = sum(h for h, _ in PROFILE)
e_bat = e_in + p_stby * (24 - night)
print(f"    battery draw per 24 h: {e_bat:.0f} Wh -> autonomy "
      f"{BAT_V_NOM * BAT_AH * DOD / e_bat:.2f} nights")

print("\n  Duty resolution and dithering (32 MHz / 100 kHz = 320 counts)")
d = 1 - BAT_V_NOM / (vled + 0.06)
dvdd = BAT_V_NOM / (1 - d) ** 2          # dVout/dD
r_dyn = LED_N_SERIES * 0.5               # string dynamic resistance, ohm (estimate)
step_v = dvdd / 320
print(f"    one count: VBUS step {step_v*1e3:.0f} mV -> LED current step "
      f"{step_v/r_dyn*1e3:.0f} mA without dithering")
for bits in (4, 6):
    print(f"    {bits}-bit sigma-delta dither: {step_v/r_dyn/2**bits*1e3:.1f} mA effective step")
cbus = 6 * 4.7e-6 * 0.5                  # six 4.7 uF 100 V X7R, about half left at 35 V
f0 = (1 - d) / (2 * 3.14159 * sqrt(L_SH * cbus))
print(f"    VBUS LC double pole about {f0/1e3:.1f} kHz (47 uH, ~14 uF effective plus C17); "
      f"firmware loop 10 kHz, crossover 100-200 Hz")
dmax = 13.6 / 15.5
print(f"    charger: hot-panel duty {dmax:.3f}; Q4 stays on about "
      f"{((1 - dmax) * 10e-6 - 2 * DTIME) * 1e9:.0f} ns per cycle (bootstrap refresh)")

print("\n  ADC (12-bit, 2.048 V internal reference)")
lsb = 2.048 / 4096
for name, v in (("Iled full (INA181A1 x20, 0.1 Ohm)", 0.565 * 0.1 * 20),
                ("Iled 30 %", 0.3 * 0.565 * 0.1 * 20),
                ("Ichg 5.8 A (INA181A3 x100, 2 mOhm, REF=GND)", 5.8 * 0.002 * 100),
                ("Ichg 0.3 A asynchronous threshold", 0.3 * 0.002 * 100),
                ("Idis 1.84 A (INA181A3 x100, R12 reversed)", 1.84 * 0.002 * 100),
                ("Idis 2.5 A firmware limit", 2.5 * 0.002 * 100),
                ("Idis 3.0 A hardware trip", 3.0 * 0.002 * 100)):
    print(f"    {name:<46s} {v:5.3f} V = {v/lsb:5.0f} counts")

print("\n  Fault thresholds from VREF25 (LM4040-2.5)")
for nm, r1, r2, scale, unit in (("REF_A LED current", 3.92, 10, 1 / (0.1 * 20), "A"),
                                ("REF_B VBUS OVP", 3.01, 10, 22.5, "V"),
                                ("REF_C charge OC", 8.06, 10, 1 / (0.002 * 100), "A"),
                                ("REF_D battery OV", 6.81, 10, 10.1, "V"),
                                ("REF_E discharge OC", 31.6, 10, 1 / (0.002 * 100), "A")):
    ref = 2.5 * r2 / (r1 + r2)
    lo, hi = ref * 0.98 * scale, ref * 1.02 * scale          # 0.5 % ref + 1 % resistors, rough
    print(f"    {nm:<20s} {ref:.4f} V -> {ref*scale:5.2f} {unit} "
          f"(about {lo:.2f}-{hi:.2f} {unit})")

print("\n  Chain efficiency, SC95F8523 version")
print(f"    battery->LED {e_led*100:.1f} % (whole night {avg*100:.1f} %), "
      f"panel->battery {0.99*eff_c2*100:.1f} %, "
      f"panel->LED incl. battery {0.99*eff_c2*BAT_ROUNDTRIP*e_led*100:.1f} %")
