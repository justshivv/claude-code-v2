#!/usr/bin/env python3
"""Generate the KiCad 7 project for the SC95F8523 solar street light.

Every component, its position and the net on each pin are listed below as
data. The script writes:

  solar_light.kicad_pro / .kicad_sch (root)   project and root sheet
  charger.kicad_sch, led_driver.kicad_sch,     the four sub-sheets
  controller.kicad_sch, drivers.kicad_sch
  solar_light.kicad_sym + sym-lib-table        custom symbols (SC95F8523, EG2132, BMS)

Connections are made with a short wire from each pin to a global label or
a power symbol, so the netlist is exactly the PIN->NET table below.
`verify.py` exports the netlist with kicad-cli and checks it against this
table.

Library symbols are copied from the KiCad 7 symbol library installed at
/usr/share/kicad/symbols (set KICAD_SYMBOL_DIR to override).
"""
import json
import math
import os
import re
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from sexp import parse, dump  # noqa: E402

SYMDIR = os.environ.get('KICAD_SYMBOL_DIR', '/usr/share/kicad/symbols')
PROJECT = 'solar_light'
ROOT_UUID = '4d1f6c3e-0b55-4c8e-9a51-5f2a1d3c0001'
NS = uuid.UUID('6f1a8f8e-2c4b-4a3e-9b0e-111111111111')
_counter = [0]


def uid(tag=None):
    """Deterministic UUIDs so regenerating gives a stable diff."""
    _counter[0] += 1
    return str(uuid.uuid5(NS, f'{tag}-{_counter[0]}'))


def q(s):
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n') + '"'


def f(v):
    return f'{v:.4f}'.rstrip('0').rstrip('.') if isinstance(v, float) else str(v)


POWER_NETS = {'GND': ('power:GND', 270), '+5V': ('power:+5V', 90),
              '+10V': ('power:+10V', 90)}
NC = 'NC'

# ---------------------------------------------------------------------------
# Footprints (checked against the KiCad 7 footprint library by verify.py)
# ---------------------------------------------------------------------------
R0603 = 'Resistor_SMD:R_0603_1608Metric'
R1206 = 'Resistor_SMD:R_1206_3216Metric'
R2512 = 'Resistor_SMD:R_2512_6332Metric'
C0603 = 'Capacitor_SMD:C_0603_1608Metric'
C1206 = 'Capacitor_SMD:C_1206_3216Metric'
C1210 = 'Capacitor_SMD:C_1210_3225Metric'
CP63 = 'Capacitor_SMD:CP_Elec_6.3x7.7'
CP8 = 'Capacitor_SMD:CP_Elec_8x10'
TANT_A = 'Capacitor_Tantalum_SMD:CP_EIA-3216-18_Kemet-A'
D_SMB = 'Diode_SMD:D_SMB'
D_SMC = 'Diode_SMD:D_SMC'
TB2 = 'TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal'
PH2 = 'Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical'
HDR3 = 'Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical'
HDR4 = 'Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical'
SOIC8 = 'Package_SO:SOIC-8_3.9x4.9mm_P1.27mm'
SOIC14 = 'Package_SO:SOIC-14_3.9x8.7mm_P1.27mm'
SOIC28W = 'Package_SO:SOIC-28W_7.5x17.9mm_P1.27mm'
SOT223 = 'Package_TO_SOT_SMD:SOT-223-3_TabPin2'
SOT23 = 'Package_TO_SOT_SMD:SOT-23'
XTAL = 'Crystal:Crystal_SMD_3215-2Pin_3.2x1.5mm'


class Comp:
    def __init__(self, ref, lib, value, x, y, rot=0, pins=None, fp='', unit=1,
                 board=True, desc=None, refpos=None):
        self.ref, self.lib, self.value = ref, lib, value
        self.x, self.y, self.rot = x, y, rot
        self.pins = pins or {}
        self.fp, self.unit, self.board = fp, unit, board
        self.desc = desc
        self.refpos = refpos


def R(ref, val, x, y, n1, n2, rot=0, fp=R0603, **kw):
    return Comp(ref, 'Device:R', val, x, y, rot, {'1': n1, '2': n2}, fp, **kw)


def C(ref, val, x, y, n1, n2, rot=0, fp=C0603, **kw):
    return Comp(ref, 'Device:C', val, x, y, rot, {'1': n1, '2': n2}, fp, **kw)


def CP(ref, val, x, y, n1, n2, rot=0, fp=CP63, **kw):
    return Comp(ref, 'Device:C_Polarized', val, x, y, rot, {'1': n1, '2': n2}, fp, **kw)


def NMOS(ref, val, x, y, g, d, s, rot=0, fp='', **kw):
    return Comp(ref, 'Device:Q_NMOS_GDS', val, x, y, rot, {'1': g, '2': d, '3': s}, fp, **kw)


def FLAG(ref, x, y, net, rot=0):
    return Comp(ref, 'power:PWR_FLAG', 'PWR_FLAG', x, y, rot, {'1': net}, unit=1)


# ---------------------------------------------------------------------------
# Sheet 1: shared power stage (MPPT buck by day, LED boost by night)
# ---------------------------------------------------------------------------
def divider(rt, rb, cc, vt, vb, x, y, top, mid, cval='100n'):
    """Top resistor, bottom resistor and filter cap on the mid node."""
    return [R(rt, vt, x, y, top, mid), R(rb, vb, x, y + 35.56, mid, 'GND'),
            C(cc, cval, x + 12.7, y + 35.56, mid, 'GND')]


S1 = [
    Comp('PV1', 'Device:Solar_Cells', '80 W panel', 25.4, 90.17, 0,
         {'1': 'VBUS', '2': 'PV_N'}, board=False),
    Comp('J1', 'Connector_Generic:Conn_01x02', 'PANEL', 50.8, 90.17, 180,
         {'1': 'VBUS', '2': 'PV_N'}, TB2, refpos=((48.26, 81.28), (48.26, 97.79))),
    Comp('D3', 'Device:D_TVS', 'SMBJ28CA', 86.36, 90.17, 90, {'1': 'PV_N', '2': 'VBUS'}, D_SMB,
         refpos=((88.9, 88.9), (88.9, 91.44))),
    # panel negative-lead sense: Vpanel = VBUS - PV_N (same 22.5:1 ratio as R5/R6)
    *divider('R1', 'R2', 'C20', '430k', '20k', 111.76, 76.2, 'PV_N', 'PVN_SNS'),
    # PV reverse-polarity / night-isolation FET in the panel negative lead, switched by U1 (PV_EN)
    R('R50', '100', 147.32, 104.14, 'PV_EN', 'Q7_G', rot=90),
    R('R51', '100k', 157.48, 124.46, 'Q7_G', 'GND'),
    NMOS('Q7', '60V 6mOhm@4.5V LL', 172.72, 104.14, 'Q7_G', 'PV_N', 'GND'),
    C('C3', '4.7u 100V', 195.58, 96.52, 'VBUS', 'GND', fp=C1210),
    C('C7', '4.7u 100V', 213.36, 96.52, 'VBUS', 'GND', fp=C1210),
    C('C8', '4.7u 100V', 231.14, 96.52, 'VBUS', 'GND', fp=C1210),
    NMOS('Q3', '60V 5mOhm', 271.78, 76.2, 'HO', 'VBUS', 'SW_C'),
    NMOS('Q4', '60V 5mOhm', 271.78, 124.46, 'LO', 'SW_C', 'GND'),
    Comp('D1', 'Device:D_Schottky', '60V 3A', 304.8, 76.2, 270,
         {'1': 'VBUS', '2': 'SW_C'}, D_SMC, refpos=((307.34, 74.93), (307.34, 77.47))),
    Comp('D2', 'Device:D_Schottky', '60V 5A', 304.8, 124.46, 270,
         {'1': 'SW_C', '2': 'GND'}, D_SMC, refpos=((307.34, 123.19), (307.34, 125.73))),
    Comp('L2', 'Device:L', '47uH 8A', 337.82, 99.06, 90, {'1': 'SW_C', '2': 'VCHG'}),
    C('C12', '22u 25V', 35.56, 175.26, 'VCHG', 'GND', fp=C1210),
    C('C13', '22u 25V', 50.8, 175.26, 'VCHG', 'GND', fp=C1210),
    CP('C14', '220u 25V', 66.04, 175.26, 'VCHG', 'GND', fp=CP8),
    R('R12', '2m 1W', 99.06, 170.18, 'VCHG', 'VCHG_SH', rot=90, fp=R2512),
    Comp('F1', 'Device:Fuse', '10A', 134.62, 170.18, 90, {'1': 'VCHG_SH', '2': 'VBAT'}),
    *divider('R3', 'R4', 'C21', '91k', '10k', 165.1, 157.48, 'VBAT', 'VBAT_SNS'),
    Comp('J2', 'Connector_Generic:Conn_01x02', 'BATTERY', 220.98, 175.26, 0,
         {'1': 'VBAT', '2': 'BAT_N'}, TB2, refpos=((218.44, 168.91), (218.44, 182.88))),
    # battery reverse-polarity protection: N-FET in the battery negative lead
    R('R49', '100k', 238.76, 195.58, 'VBAT', 'Q6_G'),
    Comp('D17', 'Device:D_Zener', '12V (BZT52C12)', 251.46, 205.74, 270,
         {'1': 'Q6_G', '2': 'GND'}, 'Diode_SMD:D_SOD-123', refpos=((254.0, 204.47), (254.0, 207.01))),
    C('C52', '100n', 271.78, 205.74, 'Q6_G', 'GND'),
    NMOS('Q6', '40V 3mOhm (reverse battery)', 299.72, 203.2, 'Q6_G', 'BAT_N', 'GND'),
    FLAG('#FLG02', 236.22, 152.4, 'VBAT'),
    FLAG('#FLG03', 251.46, 152.4, 'GND'),
    Comp('BT1', 'Device:Battery', 'LiFePO4 4S5P 12.8V 30Ah', 279.4, 165.1, 0,
         {'1': 'VBAT', '2': '~'}, board=False),
    Comp('BMS1', 'solar_light:BMS_4S', 'BMS 4S >=10A', 279.4, 176.53, 0,
         {'1': '~', '2': 'BAT_N'}, board=False, refpos=((285.75, 175.26), (285.75, 177.8))),
    C('C9', '4.7u 100V', 320.04, 175.26, 'VBUS', 'GND', fp=C1210),
    C('C18', '4.7u 100V', 337.82, 175.26, 'VBUS', 'GND', fp=C1210),
    C('C19', '4.7u 100V', 355.6, 175.26, 'VBUS', 'GND', fp=C1210),
    CP('C17', '47u 63V', 373.38, 175.26, 'VBUS', 'GND', fp=CP8),
    *divider('R5', 'R6', 'C24', '430k', '20k', 387.35, 152.4, 'VBUS', 'VBUS_SNS'),
]
S1_NOTES = [
    (25.4, 30.48, 'Sheet 1: shared power stage. One half-bridge (Q3/Q4, U4 EG2132 on sheet 4) and one inductor (L2).\n'
     'Day: synchronous buck VBUS (panel) -> battery, MPPT.  Night: the same bridge runs as a synchronous boost '
     'battery -> VBUS, which feeds the LED string (sheet 2).', 1.8),
    (304.8, 144.78, 'VBUS bus capacitors: C3, C7, C8, C9, C18, C19, C17', 1.27),
    (127.0, 55.88, 'Q7: panel reverse polarity and night isolation.\n'
     'U1 turns it on (PV_EN high) only when the panel voltage\n'
     '(VBUS - PV_N) is above the battery voltage and the boost is off.', 1.27),
    (25.4, 226.06,
     'Notes\n'
     '- PV1: 80 W mono panel, Vmp 18-20 V, Voc <= 23 V (36 cells). Off-board, connects through J1. Panel Voc must stay '
     'below the LED string\'s turn-on voltage (about 30 V): no 72-cell panels.\n'
     '- Q3, Q4: 60 V N-MOSFET, Rds(on) <= 5 mOhm, Qg <= 30 nC. L2: 47 uH, Isat >= 8 A, DCR <= 18 mOhm '
     '(shared by both modes). F1: 10 A. These have no footprint yet.\n'
     '- Q7 (panel negative lead): 60 V logic-level N-MOSFET, <= 6 mOhm at 4.5 V, no footprint yet. Off: its body diode blocks a '
     'reversed panel and, at night, current from VBUS back through the panel. On: removes the diode drop by day.\n'
     '   R51 holds Q7 off during reset. The panel voltage is VBUS - PV_N (R5/R6 and R1/R2, both 22.5:1). D3 sits across the panel terminals.\n'
     '- D2 (across Q4) carries the current in the buck dead time; D1 (across Q3) in the boost dead time.\n'
     '- Everything on VBUS / PV_N / SW_C is rated 60 V or more; bus capacitors are 100 V X7R plus a 63 V polymer.\n'
     '- R5/R6: ADC reading of VBUS (panel voltage by day, LED voltage at night) and the 43.2 V over-voltage trip.\n'
     '- R12 is a Kelvin shunt: route VCHG and VCHG_SH to U5 as a tight pair. Hot loop C3/C7/C8 -> Q3 -> Q4 as small as possible.\n'
     '- BT1 (LiFePO4 4S5P, 12.8 V 30 Ah) and BMS1 are off-board; they connect through J2.\n'
     '- Reverse battery: Q6 sits in the battery negative lead (J2 pin 2, BAT_N). Correct polarity: the body diode conducts, '
     'then R49 lifts the gate to the battery voltage and Q6 turns on (current flows both ways).\n'
     '   Reversed: the gate is at or below the source, Q6 stays off and its body diode blocks. D17 clamps Vgs to 12 V. '
     'Q6: 40-60 V N-MOSFET, <= 3 mOhm at 10 V, no footprint yet.', 1.5),
]

# ---------------------------------------------------------------------------
# Sheet 2: LED output (string on VBUS, disconnect and current sense)
# ---------------------------------------------------------------------------
S2 = [
    Comp('J6', 'Connector_Generic:Conn_01x02', 'LED STRING', 76.2, 96.52, 0,
         {'1': 'VBUS', '2': 'LED_K'}, TB2, refpos=((73.66, 90.17), (73.66, 104.14))),
    R('R21', '100', 101.6, 99.06, 'LED_EN', 'Q2_G', rot=90),
    R('R22', '100k', 114.3, 119.38, 'Q2_G', 'GND'),
    NMOS('Q2', '60V 20mOhm LL', 137.16, 99.06, 'Q2_G', 'LED_K', 'ILED_P', fp=SOT23),
    R('R14', '0.1 1%', 139.7, 134.62, 'ILED_P', 'GND', fp=R1206),
]
# 12 LEDs in series on the LED board (off-board), pins touching end to end
for i in range(12):
    x = 63.5 + i * 7.62
    S2.append(Comp(f'D{4 + i}', 'Device:LED', '12x 3535 LED, 0.565 A' if i == 0 else '3535',
                   x, 172.72, 180,
                   {'2': 'VBUS' if i == 0 else '~', '1': 'LED_K' if i == 11 else '~'},
                   board=False, refpos=((x - 1.905, 167.64), (63.5 - 3.81, 179.07)),
                   desc='hideval' if i else None))
S2_NOTES = [
    (25.4, 30.48, 'Sheet 2: LED output. The string runs from VBUS, which the shared bridge (sheet 1) boosts to '
     'about 35.4 V at night. 12 LEDs, 0.565 A = 20 W.', 2.0),
    (25.4, 154.94, 'LED board (off-board, excluded from PCB): D4-D15 in series '
     'between J6 pin 1 (VBUS) and J6 pin 2 (LED_K). NTC2 for the LED board is on sheet 3.', 1.5),
    (25.4, 200.66,
     'Notes\n'
     '- By day VBUS is the panel voltage (<= 23 V), below the string\'s turn-on voltage, and Q2 is off.\n'
     '- Q2: logic-level 60 V N-MOSFET, Rds(on) <= 20 mOhm at 4.5 V (SOT-23 footprint assumes G-S-D = 1-2-3; check the part).\n'
     '- Q2 opens the string on a short or at dusk/dawn changeover. U2A (sheet 4) trips FLT above 0.9 A of LED current.\n'
     '- LED current is regulated in firmware from R14 through U6. Kelvin connect ILED_P and the R14 ground pad to U6.', 1.5),
]

# ---------------------------------------------------------------------------
# Sheet 3: SC95F8523, supplies, connectors
# ---------------------------------------------------------------------------
U1_PINS = {'1': '+5V', '2': NC, '3': 'GND', '4': 'XIN', '5': 'XOUT', '6': 'RST',
           '7': 'TCK', '8': 'TDIO', '9': 'PIR_IN', '10': 'LED_EN', '11': 'IDIS',
           '12': 'NTC_LED', '13': 'NTC_BAT', '14': 'VBUS_SNS', '15': 'ILED',
           '16': 'ICHG', '17': 'VBAT_SNS', '18': 'PVN_SNS', '19': 'RXD', '20': 'TXD',
           '21': NC, '22': NC, '23': 'PV_EN', '24': 'FLT', '25': NC, '26': NC,
           '27': 'LI', '28': 'HI'}

S3 = [
    Comp('U1', 'solar_light:SC95F8523', 'SC95F8523 (SOP28)', 101.6, 104.14, 0, U1_PINS, SOIC28W,
         refpos=((76.2, 82.55), (76.2, 125.73))),
    C('C10', '100n', 33.02, 175.26, '+5V', 'GND'),
    C('C11', '10u', 48.26, 175.26, '+5V', 'GND', fp=C1206),
    R('R9', '10k', 63.5, 175.26, '+5V', 'RST'),
    Comp('Y1', 'Device:Crystal', '32.768kHz', 101.6, 172.72, 0, {'1': 'XIN', '2': 'XOUT'}, XTAL,
         refpos=((99.06, 166.37), (96.52, 177.8))),
    C('C25', '12p', 86.36, 200.66, 'XIN', 'GND'),
    C('C26', '12p', 116.84, 200.66, 'XOUT', 'GND'),
    # gate-drive supply: battery through an RC filter (EG2132 VCC 9-20 V)
    R('R47', '10', 205.74, 66.04, 'VBAT', 'VDRV', rot=90, fp=R0603),
    C('C49', '10u 25V', 223.52, 78.74, 'VDRV', 'GND', fp=C1206),
    C('C50', '100n', 238.76, 78.74, 'VDRV', 'GND'),
    FLAG('#FLG04', 254.0, 60.96, 'VDRV'),
    # 5 V logic rail
    Comp('U9', 'Regulator_Linear:L78L05_SOT89', 'L78L05 (LM78L05)', 213.36, 134.62, 0,
         {'1': '+5V', '2': 'GND', '3': 'VBAT'}, 'Package_TO_SOT_SMD:SOT-89-3',
         refpos=((199.39, 127.0), (208.28, 127.0))),
    C('C30', '1u 50V', 187.96, 144.78, 'VBAT', 'GND', fp=C1206),
    C('C31', '10u 16V', 238.76, 144.78, '+5V', 'GND', fp=C1206),
    # NTCs
    R('R10', '100k 1%', 330.2, 152.4, '+5V', 'NTC_BAT'),
    C('C32', '100n', 342.9, 175.26, 'NTC_BAT', 'GND'),
    Comp('J7', 'Connector_Generic:Conn_01x02', 'NTC BAT', 368.3, 175.26, 0,
         {'1': 'NTC_BAT', '2': 'GND'}, PH2, refpos=((365.76, 168.91), (365.76, 182.88))),
    Comp('TH1', 'Device:Thermistor_NTC', '10k B3950', 391.16, 175.26, 0,
         {'1': 'NTC_BAT', '2': 'GND'}, board=False),
    R('R11', '100k 1%', 330.2, 195.58, '+5V', 'NTC_LED'),
    C('C33', '100n', 342.9, 218.44, 'NTC_LED', 'GND'),
    Comp('J8', 'Connector_Generic:Conn_01x02', 'NTC LED', 368.3, 218.44, 0,
         {'1': 'NTC_LED', '2': 'GND'}, PH2, refpos=((365.76, 212.09), (365.76, 226.06))),
    Comp('TH2', 'Device:Thermistor_NTC', '10k B3950', 391.16, 218.44, 0,
         {'1': 'NTC_LED', '2': 'GND'}, board=False),
    # Connectors
    Comp('J3', 'Connector_Generic:Conn_01x04', 'PROG', 175.26, 180.34, 0,
         {'1': '+5V', '2': 'TCK', '3': 'TDIO', '4': 'GND'}, HDR4,
         refpos=((172.72, 173.99), (172.72, 189.23))),
    Comp('J4', 'Connector_Generic:Conn_01x03', 'PIR', 175.26, 203.2, 0,
         {'1': '+5V', '2': 'PIR_IN', '3': 'GND'}, HDR3,
         refpos=((172.72, 196.85), (172.72, 209.55))),
    R('R28', '100k', 143.51, 215.9, 'PIR_IN', 'GND'),
    Comp('J5', 'Connector_Generic:Conn_01x03', 'UART', 175.26, 226.06, 0,
         {'1': 'TXD', '2': 'RXD', '3': 'GND'}, HDR3,
         refpos=((172.72, 219.71), (172.72, 232.41))),
]
S3_NOTES = [
    (25.4, 30.48, 'Sheet 3: SC95F8523 controller, supplies and connectors. '
     'Pin numbers: SOP28/TSSOP28 (SinOne datasheet V0.3).', 2.0),
    (172.72, 40.64, 'Gate-drive supply VDRV = battery (11.2-14.6 V) through R47/C49.\n'
     'EG2132 VCC range is 9-20 V (UVLO 7.1 V on, 6.8 V off), so no regulator.', 1.5),
    (172.72, 116.84, '5 V logic rail, always on. L78L05: about 3-6 mA quiescent, +/-5 %.\n'
     'ADC uses the internal 2.048 V reference; fault thresholds use U10 (sheet 4).', 1.5),
    (320.04, 137.16, 'NTC inputs: 100k pull-up, 10k B3950 NTC (off-board),\n'
     '12-bit ADC with 2.048 V reference.', 1.5),
    (25.4, 238.76,
     'Notes\n'
     '- Unused pins P1.0, P0.6, P0.7, PWM2 and PWM3: set as outputs driven low in firmware.\n'
     '- NTC readings scale with the 5 V rail: correct them with the internal 1/4 VDD ADC channel.\n'
     '- C25/C26: use the load capacitance from the crystal datasheet (typ. 10-15 pF).\n'
     '- Every ADC divider has 100 nF at the divider. Analog ground (dividers, NTCs, U5/U6) joins '
     'power ground at one point near R14.\n'
     '- J3: SinOne 2-wire programming (tCK/tDIO). J4: PIR / motion sensor. J5: service UART.', 1.5),
]

# ---------------------------------------------------------------------------
# Sheet 4: gate driver, current sense, fault comparators
# ---------------------------------------------------------------------------
S4 = [
    Comp('U4', 'solar_light:EG2132', 'EG2132', 76.2, 76.2, 0,
         {'1': 'VDRV', '2': 'HI', '3': 'LI', '4': 'GND', '5': 'LO_DRV', '6': 'SW_C',
          '7': 'HO_DRV', '8': 'HB'}, SOIC8, refpos=((68.58, 66.04), (68.58, 86.36))),
    R('R29', '10k', 35.56, 106.68, 'HI', 'GND'),
    R('R30', '10k', 48.26, 106.68, 'LI', 'GND'),
    C('C34', '1u 25V', 30.48, 50.8, 'VDRV', 'GND', fp=C1206),
    C('C35', '100n', 45.72, 50.8, 'VDRV', 'GND'),
    Comp('D16', 'Device:D', 'ES1D (bootstrap)', 132.08, 50.8, 0, {'1': 'HB', '2': 'VDRV'},
         'Diode_SMD:D_SMA'),
    R('R31', '2.2', 127.0, 71.12, 'HO_DRV', 'HO', rot=90),
    R('R32', '2.2', 127.0, 96.52, 'LO_DRV', 'LO', rot=90),
    C('C36', '100n 25V', 152.4, 81.28, 'HB', 'SW_C'),
    # current sense
    Comp('U5', 'Amplifier_Current:INA181', 'INA181A3', 205.74, 71.12, 0,
         {'1': 'U5_OUT', '2': 'GND', '3': 'VCHG', '4': 'VCHG_SH', '5': 'GND', '6': '+5V'},
         'Package_TO_SOT_SMD:SOT-23-6', refpos=((210.82, 62.23), (210.82, 80.01))),
    R('R36', '1k', 246.38, 71.12, 'U5_OUT', 'ICHG', rot=90),
    C('C39', '10n', 264.16, 83.82, 'ICHG', 'GND'),
    C('C40', '100n', 180.34, 50.8, '+5V', 'GND'),
    Comp('U6', 'Amplifier_Current:INA181', 'INA181A1', 205.74, 134.62, 0,
         {'1': 'U6_OUT', '2': 'GND', '3': 'ILED_P', '4': 'GND', '5': 'GND', '6': '+5V'},
         'Package_TO_SOT_SMD:SOT-23-6', refpos=((210.82, 125.73), (210.82, 143.51))),
    R('R37', '1k', 246.38, 134.62, 'U6_OUT', 'ILED', rot=90),
    C('C41', '10n', 264.16, 147.32, 'ILED', 'GND'),
    C('C42', '100n', 180.34, 114.3, '+5V', 'GND'),
    # battery discharge current: same shunt R12, inputs reversed (unidirectional, REF = GND)
    Comp('U8', 'Amplifier_Current:INA181', 'INA181A3', 76.2, 144.78, 0,
         {'1': 'U8_OUT', '2': 'GND', '3': 'VCHG_SH', '4': 'VCHG', '5': 'GND', '6': '+5V'},
         'Package_TO_SOT_SMD:SOT-23-6', refpos=((81.28, 135.89), (81.28, 153.67))),
    R('R52', '1k', 106.68, 144.78, 'U8_OUT', 'IDIS', rot=90),
    C('C53', '10n', 121.92, 157.48, 'IDIS', 'GND'),
    C('C54', '100n', 50.8, 139.7, '+5V', 'GND'),
    # discharge over-current comparator (U11A) and its threshold
    Comp('U11', 'Comparator:LM2903', 'LM2903', 152.4, 144.78, 0,
         {'2': 'IDIS', '3': 'REF_E', '1': 'FLT'}, SOIC8, unit=1),
    Comp('U11', 'Comparator:LM2903', 'LM2903 (spare)', 152.4, 170.18, 0,
         {'5': 'GND', '6': 'VREF25', '7': NC}, SOIC8, unit=2),
    Comp('U11', 'Comparator:LM2903', 'LM2903', 182.88, 157.48, 0,
         {'8': '+5V', '4': 'GND'}, SOIC8, unit=3, refpos=((187.96, 154.94), (187.96, 160.02))),
    C('C55', '100n', 198.12, 160.02, '+5V', 'GND'),
    # comparators: signal on -, threshold on +, open-collector outputs to FLT
    Comp('U2', 'Comparator:LM2901', 'LM2901', 50.8, 205.74, 0,
         {'4': 'ILED', '5': 'REF_A', '2': 'FLT'}, SOIC14, unit=1),
    Comp('U2', 'Comparator:LM2901', 'LM2901', 116.84, 205.74, 0,
         {'6': 'VBUS_SNS', '7': 'REF_B', '1': 'FLT'}, SOIC14, unit=2),
    Comp('U2', 'Comparator:LM2901', 'LM2901', 182.88, 205.74, 0,
         {'10': 'ICHG', '11': 'REF_C', '13': 'FLT'}, SOIC14, unit=3),
    Comp('U2', 'Comparator:LM2901', 'LM2901', 248.92, 205.74, 0,
         {'8': 'VBAT_SNS', '9': 'REF_D', '14': 'FLT'}, SOIC14, unit=4),
    Comp('U2', 'Comparator:LM2901', 'LM2901', 294.64, 205.74, 0,
         {'3': '+5V', '12': 'GND'}, SOIC14, unit=5, refpos=((299.72, 203.2), (299.72, 208.28))),
    C('C43', '100n', 314.96, 205.74, '+5V', 'GND'),
    R('R20', '4.7k', 330.2, 205.74, '+5V', 'FLT'),
    # 2.5 V reference for the fault thresholds
    R('R48', '2.4k', 391.16, 60.96, '+5V', 'VREF25'),
    Comp('U10', 'Reference_Voltage:LM4040DBZ-2.5', 'LM4040-2.5', 391.16, 93.98, 90,
         {'1': 'VREF25', '2': 'GND'}, SOT23, refpos=((394.97, 92.71), (394.97, 95.25))),
    C('C51', '100n', 381.0, 76.2, 'VREF25', 'GND'),
    # threshold dividers (from VREF25)
    *divider('R39', 'R40', 'C45', '3.92k 1%', '10k 1%', 279.4, 101.6, 'VREF25', 'REF_A'),
    *divider('R41', 'R42', 'C46', '3.01k 1%', '10k 1%', 302.26, 101.6, 'VREF25', 'REF_B'),
    *divider('R43', 'R44', 'C47', '8.06k 1%', '10k 1%', 325.12, 101.6, 'VREF25', 'REF_C'),
    *divider('R45', 'R46', 'C48', '6.81k 1%', '10k 1%', 347.98, 101.6, 'VREF25', 'REF_D'),
    *divider('R53', 'R54', 'C56', '31.6k 1%', '10k 1%', 370.84, 101.6, 'VREF25', 'REF_E'),
]
S4_NOTES = [
    (25.4, 30.48, 'Sheet 4: gate driver, current sense and fault comparators', 2.0),
    (284.48, 160.02, 'Fault thresholds (dividers from VREF25 = 2.500 V, U10):\n'
     'REF_A 1.80 V = 0.90 A LED current (U6 x20, R14 0.1 Ohm)\n'
     'REF_B 1.92 V = 43.2 V on VBUS\n'
     'REF_C 1.38 V = 6.9 A charge current\n'
     'REF_D 1.49 V = 15.0 V battery\n'
     'REF_E 0.60 V = 3.0 A battery discharge (U8 x100, R12 2 mOhm), U11A\n'
     'U10 current: about 0.32 mA (R48 1.04 mA minus 0.72 mA in the dividers)', 1.5),
    (25.4, 185.42, 'U2 LM2901: open-collector outputs wired together on FLT (U1 pin 24, active low, '
     'latched, 1 us filter). Signal on -, threshold on +, so a fault pulls FLT low.', 1.5),
    (25.4, 233.68,
     'Notes\n'
     '- U4 EG2132 (pins from the EGmicro datasheet V1.1): HIN = PWM0 drives Q3, LIN = PWM1 drives Q4. Both high = both off.\n'
     '   Dead time 150-350 ns is set inside U4; run the MCU PWM pair with zero dead time.\n'
     '- Day (buck): PWM0 duty = Q3 on-time. Below about 0.3 A charge current hold LIN low (asynchronous, D2 conducts).\n'
     '- Night (boost): the same pair, Q4 is the switch and Q3 the synchronous rectifier. At low LED power HIN can be held low (D1 conducts).\n'
     '- R29, R30: PWM pins go high-impedance on a FLT fault; these keep both FETs off.\n'
     '- U4 VS pin is SW_C (sheet 1). D16 (ultrafast, >=100 V) and C36 (100 nF) form the bootstrap supply.\n'
     '- U5 reads charge current (5.8 A -> 1.16 V), U8 discharge current (1.84 A -> 0.37 V, 3 A -> 0.60 V): same shunt R12, inputs swapped.\n'
     '   Both Kelvin-connect to R12. U6: LED current 0.565 A -> 1.13 V.\n'
     '- Over-current: charge U2C 6.9 A, discharge U11A 3.0 A, both pull FLT low. Firmware limits first (5.8 A charge, 2.5 A discharge).\n'
     '   U11B is spare: + to GND, - to VREF25, output open.\n'
     '- U6 IN- (pin 4) must be Kelvin-routed to the ground pad of R14, not to the nearest ground.', 1.5),
]

SHEETS = [
    ('charger', 'Shared power stage', S1, S1_NOTES),
    ('led_driver', 'LED output', S2, S2_NOTES),
    ('controller', 'Controller and supplies', S3, S3_NOTES),
    ('drivers', 'Driver, sense, protection', S4, S4_NOTES),
]


# ---------------------------------------------------------------------------
# Custom symbols
# ---------------------------------------------------------------------------
def pin(kind, x, y, ang, name, num, length=5.08, hide=False):
    return (f'(pin {kind} line (at {f(x)} {f(y)} {ang}) (length {f(length)}){" hide" if hide else ""} '
            f'(name {q(name)} (effects (font (size 1.27 1.27)))) '
            f'(number {q(num)} (effects (font (size 1.27 1.27)))))')


def prop(name, val, x, y, hide=False, justify=None):
    j = f' (justify {justify})' if justify else ''
    return (f'(property {q(name)} {q(val)} (at {f(x)} {f(y)} 0) '
            f'(effects (font (size 1.27 1.27)){j}{" hide" if hide else ""}))')


def custom_symbols():
    out = {}
    # SC95F8523, 28 pins
    left = [('1', 'VDD', 'power_in'), ('2', 'P1.0/CMOD', 'bidirectional'), ('3', 'VSS', 'power_in'),
            ('4', 'P5.1/OSCI', 'bidirectional'), ('5', 'P5.0/OSCO', 'bidirectional'),
            ('6', 'P1.1/RST', 'bidirectional'), ('7', 'P1.2/tCK', 'bidirectional'),
            ('8', 'P1.3/tDIO', 'bidirectional'), ('9', 'P1.4/AIN9', 'bidirectional'),
            ('10', 'P1.5/AIN8', 'bidirectional'), ('11', 'P1.6/AIN7', 'bidirectional'),
            ('12', 'P1.7/AIN6', 'bidirectional'), ('13', 'P2.7/AIN5/PWM7', 'bidirectional'),
            ('14', 'P2.6/AIN4/PWM6', 'bidirectional')]
    right = [('28', 'P0.0/PWM0', 'bidirectional'), ('27', 'P0.1/PWM1', 'bidirectional'),
             ('26', 'P0.2/PWM2', 'bidirectional'), ('25', 'P0.3/PWM3', 'bidirectional'),
             ('24', 'P0.4/FLT', 'bidirectional'), ('23', 'P0.5', 'bidirectional'),
             ('22', 'P0.6', 'bidirectional'), ('21', 'P0.7', 'bidirectional'),
             ('20', 'P2.0/USTX0', 'bidirectional'), ('19', 'P2.1/USRX0', 'bidirectional'),
             ('18', 'P2.2/AIN0', 'bidirectional'), ('17', 'P2.3/AIN1', 'bidirectional'),
             ('16', 'P2.4/AIN2/PWM4', 'bidirectional'), ('15', 'P2.5/AIN3/PWM5', 'bidirectional')]
    pins = []
    for i, (num, name, kind) in enumerate(left):
        pins.append(pin(kind, -25.4, 16.51 - i * 2.54, 0, name, num))
    for i, (num, name, kind) in enumerate(right):
        pins.append(pin(kind, 25.4, 16.51 - i * 2.54, 180, name, num))
    out['SC95F8523'] = (
        '(symbol "SC95F8523" (pin_names (offset 1.016)) (in_bom yes) (on_board yes) '
        + prop('Reference', 'U', -20.32, 20.32, justify='left')
        + prop('Value', 'SC95F8523', -20.32, -20.32, justify='left')
        + prop('Footprint', SOIC28W, 0, -22.86, hide=True)
        + prop('Datasheet', 'http://www.socmcu.com', 0, -25.4, hide=True)
        + prop('ki_description', 'SinOne 1T 8051 MCU, 32 KB flash, 12-bit ADC, 8x16-bit PWM, 28-pin', 0, 0, hide=True)
        + '(symbol "SC95F8523_0_1" (rectangle (start -20.32 19.05) (end 20.32 -19.05) '
          '(stroke (width 0.254) (type default)) (fill (type background))))'
        + '(symbol "SC95F8523_1_1" ' + ' '.join(pins) + '))')
    # EG2132 (EGmicro datasheet V1.1, SOP-8): 1 VCC, 2 HIN, 3 LIN, 4 GND, 5 LO, 6 VS, 7 HO, 8 VB
    epins = [pin('input', -12.7, 3.81, 0, 'HIN', '2'), pin('input', -12.7, 1.27, 0, 'LIN', '3'),
             pin('power_in', -12.7, -1.27, 0, 'VCC', '1'), pin('power_in', -12.7, -3.81, 0, 'GND', '4'),
             pin('passive', 12.7, 3.81, 180, 'VB', '8'), pin('output', 12.7, 1.27, 180, 'HO', '7'),
             pin('passive', 12.7, -1.27, 180, 'VS', '6'), pin('output', 12.7, -3.81, 180, 'LO', '5')]
    out['EG2132'] = (
        '(symbol "EG2132" (pin_names (offset 1.016)) (in_bom yes) (on_board yes) '
        + prop('Reference', 'U', -7.62, 7.62, justify='left')
        + prop('Value', 'EG2132', -7.62, -7.62, justify='left')
        + prop('Footprint', SOIC8, 0, -10.16, hide=True)
        + prop('Datasheet', 'https://www.egmicro.com', 0, -12.7, hide=True)
        + prop('ki_description', '300 V half-bridge driver, HIN/LIN, 1.0/1.5 A, internal dead time, SOP-8', 0, 0, hide=True)
        + '(symbol "EG2132_0_1" (rectangle (start -7.62 6.35) (end 7.62 -6.35) '
          '(stroke (width 0.254) (type default)) (fill (type background))))'
        + '(symbol "EG2132_1_1" ' + ' '.join(epins) + '))')
    # BMS (off-board)
    out['BMS_4S'] = (
        '(symbol "BMS_4S" (pin_names (offset 1.016) hide) (in_bom no) (on_board no) '
        + prop('Reference', 'BMS', 6.35, 1.27, justify='left')
        + prop('Value', 'BMS_4S', 6.35, -1.27, justify='left')
        + prop('Footprint', '', 0, 0, hide=True) + prop('Datasheet', '~', 0, 0, hide=True)
        + '(symbol "BMS_4S_0_1" (rectangle (start -5.08 3.81) (end 5.08 -3.81) '
          '(stroke (width 0.254) (type default)) (fill (type background))) '
          '(text "4S BMS" (at 0 0 0) (effects (font (size 1.27 1.27)))))'
        + '(symbol "BMS_4S_1_1" ' + pin('passive', 0, 6.35, 270, 'B-', '1', 2.54)
        + ' ' + pin('passive', 0, -6.35, 90, 'P-', '2', 2.54) + '))')
    return out


# ---------------------------------------------------------------------------
# Library symbol loading
# ---------------------------------------------------------------------------
_libcache = {}


def load_lib(lib):
    if lib not in _libcache:
        tree = parse(open(os.path.join(SYMDIR, f'{lib}.kicad_sym')).read())[0]
        _libcache[lib] = {s[1][1]: s for s in tree if isinstance(s, list) and s and s[0] == 'symbol'}
    return _libcache[lib]


def flatten(lib, name):
    syms = load_lib(lib)
    s = syms[name]
    ext = [e for e in s if isinstance(e, list) and e[0] == 'extends']
    if not ext:
        return s
    parent = flatten(lib, ext[0][1][1])
    pname = parent[1][1]
    child_props = [e for e in s if isinstance(e, list) and e[0] == 'property']
    out = ['symbol', ('S', name)]
    for e in parent[2:]:
        if isinstance(e, list) and e[0] == 'property':
            continue
        if isinstance(e, list) and e[0] == 'symbol':
            e = ['symbol', ('S', e[1][1].replace(pname, name, 1))] + e[2:]
        out.append(e)
    # put properties right after the header attributes
    head = [e for e in out[2:] if not (isinstance(e, list) and e[0] == 'symbol')]
    subs = [e for e in out[2:] if isinstance(e, list) and e[0] == 'symbol']
    return ['symbol', ('S', name)] + head + child_props + subs


CUSTOM = custom_symbols()


def symbol_def(lib_id):
    lib, name = lib_id.split(':')
    if lib == 'solar_light':
        txt = CUSTOM[name]
        tree = parse(txt)[0]
    else:
        tree = flatten(lib, name)
    return tree


def lib_symbol_text(lib_id):
    tree = symbol_def(lib_id)
    tree = ['symbol', ('S', lib_id)] + tree[2:]
    return dump(tree)


def symbol_pins(lib_id, unit):
    """[(number, name, type, x, y, angle)] for the unit (plus common unit 0)."""
    tree = symbol_def(lib_id)
    res = []
    for sub in tree:
        if not (isinstance(sub, list) and sub and sub[0] == 'symbol'):
            continue
        m = re.match(r'.*_(\d+)_(\d+)$', sub[1][1])
        u = int(m.group(1))
        if u not in (0, unit):
            continue
        for e in sub:
            if isinstance(e, list) and e and e[0] == 'pin':
                at = [a for a in e if isinstance(a, list) and a[0] == 'at'][0]
                nm = [a for a in e if isinstance(a, list) and a[0] == 'name'][0][1][1]
                num = [a for a in e if isinstance(a, list) and a[0] == 'number'][0][1][1]
                res.append((num, nm, e[1], float(at[1]), float(at[2]), int(float(at[3]))))
    return res


def xform(c, px, py):
    a = math.radians(c.rot)
    x = px * math.cos(a) - py * math.sin(a)
    y = px * math.sin(a) + py * math.cos(a)
    return round(c.x + x, 4), round(c.y - y, 4)


def snap(v):
    return round(round(v / 1.27) * 1.27, 4)


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------
def sym_instance(c, sheet_path, ref=None, value=None, hide_ref=False, hide_val=False):
    pins = symbol_pins(c.lib, c.unit)
    ref = ref or c.ref
    value = value if value is not None else c.value
    # field positions: right of the part for vertical two-pin parts, above otherwise
    two_pin = len(pins) == 2 and c.lib.startswith('Device:')
    vertical = two_pin and c.rot in (0, 180)
    if c.refpos:
        (rx, ry), (vx, vy) = c.refpos
    elif c.lib == 'Device:Q_NMOS_GDS' and c.rot == 0:
        rx, ry, vx, vy = c.x + 5.08, c.y - 1.27, c.x + 5.08, c.y + 1.27
    elif vertical:
        rx, ry, vx, vy = c.x + 2.54, c.y - 1.27, c.x + 2.54, c.y + 1.27
    elif two_pin:
        rx, ry, vx, vy = c.x - 2.54, c.y - 3.81, c.x - 2.54, c.y + 4.445
    else:
        ys = [xform(c, p[3], p[4])[1] for p in pins]
        top = min(ys + [c.y - 5.08]) - 2.54
        bot = max(ys + [c.y + 5.08]) + 2.54
        rx, ry, vx, vy = c.x - 5.08, top, c.x - 5.08, bot
    fp = c.fp
    fa = 90 if c.rot in (90, 270) else 0
    jf = 'right' if c.rot in (90, 180) else 'left'   # KiCad mirrors justification at 90/180
    hide_val = hide_val or c.desc == 'hideval' or c.lib == 'power:PWR_FLAG'
    lines = [f'(symbol (lib_id {q(c.lib)}) (at {f(c.x)} {f(c.y)} {c.rot}) (unit {c.unit})',
             f'  (in_bom {"yes" if c.board else "no"}) (on_board {"yes" if c.board else "no"}) (dnp no)',
             f'  (uuid {uid("sym")})',
             f'  (property "Reference" {q(ref)} (at {f(rx)} {f(ry)} {fa}) (effects (font (size 1.27 1.27)) (justify {jf}){" hide" if hide_ref else ""}))',
             f'  (property "Value" {q(value)} (at {f(vx)} {f(vy)} {fa}) (effects (font (size 1.27 1.27)) (justify {jf}){" hide" if hide_val else ""}))',
             f'  (property "Footprint" {q(fp)} (at {f(c.x)} {f(c.y)} {fa}) (effects (font (size 1.27 1.27)) hide))',
             f'  (property "Datasheet" "~" (at {f(c.x)} {f(c.y)} {fa}) (effects (font (size 1.27 1.27)) hide))']
    for p in pins:
        lines.append(f'  (pin {q(p[0])} (uuid {uid("pin")}))')
    lines.append(f'  (instances (project {q(PROJECT)} (path {q(sheet_path)} (reference {q(ref)}) (unit {c.unit}))))')
    lines.append(')')
    return '\n'.join(lines)


class SheetWriter:
    def __init__(self, path):
        self.items = []
        self.libs = set()
        self.path = path
        self.pwr_n = 0

    def add_power(self, net, x, y, a):
        lib, body = POWER_NETS[net]
        self.libs.add(lib)
        rot = (a - body) % 360
        PWR_COUNTER[0] += 1
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        vpos = (x + 4.6 * ca - 1.6, y - 4.6 * sa + (1.0 if sa < -0.5 else 0.0))
        c = Comp('#PWR', lib, net, x, y, rot, {'1': net}, refpos=((x, y), vpos))
        self.items.append(sym_instance(c, self.path, ref=f'#PWR{PWR_COUNTER[0]:03d}', hide_ref=True))

    def wire(self, x1, y1, x2, y2):
        self.items.append(f'(wire (pts (xy {f(x1)} {f(y1)}) (xy {f(x2)} {f(y2)})) '
                          f'(stroke (width 0) (type default)) (uuid {uid("w")}))')

    def label(self, net, x, y, a):
        just = 'left' if a in (0, 90) else 'right'
        self.items.append(
            f'(global_label {q(net)} (shape passive) (at {f(x)} {f(y)} {a}) (fields_autoplaced) '
            f'(effects (font (size 1.27 1.27)) (justify {just})) (uuid {uid("gl")}) '
            f'(property "Intersheetrefs" "${{INTERSHEET_REFS}}" (at {f(x)} {f(y)} 0) '
            f'(effects (font (size 1.27 1.27)) hide)))')

    def noconnect(self, x, y):
        self.items.append(f'(no_connect (at {f(x)} {f(y)}) (uuid {uid("nc")}))')

    def text(self, x, y, s, size=1.27):
        self.items.append(f'(text {q(s)} (at {f(x)} {f(y)} 0) '
                          f'(effects (font (size {size} {size})) (justify left top)) (uuid {uid("t")}))')

    def component(self, c):
        self.libs.add(c.lib)
        if c.lib == 'power:PWR_FLAG':
            PWR_COUNTER[0] += 1
            self.items.append(sym_instance(c, self.path, ref=f'#FLG{PWR_COUNTER[0]:03d}', hide_ref=True,
                                           hide_val=False))
        else:
            self.items.append(sym_instance(c, self.path))
        done = set()
        for (num, name, kind, px, py, ang) in symbol_pins(c.lib, c.unit):
            net = c.pins.get(num)
            if net is None:
                raise SystemExit(f'{c.ref}: pin {num} ({name}) has no net')
            x, y = xform(c, px, py)
            if (x, y) in done:          # stacked pins (e.g. LT3010 GND + EP)
                continue
            done.add((x, y))
            if net == NC:
                self.noconnect(x, y)
                continue
            if net == '~':          # joined by touching another pin
                continue
            a = (ang + 180 + c.rot) % 360
            L = 5.08 if (net in POWER_NETS and a in (0, 180)) else 2.54
            x2 = round(x + L * math.cos(math.radians(a)), 4)
            y2 = round(y - L * math.sin(math.radians(a)), 4)
            self.wire(x, y, x2, y2)
            if net in POWER_NETS:
                self.add_power(net, x2, y2, a)
            else:
                self.label(net, x2, y2, a)

    def write(self, fn, title, page, paper='A3'):
        libs = ''.join(lib_symbol_text(l) + '\n' for l in sorted(self.libs))
        body = '\n'.join(self.items)
        txt = (f'(kicad_sch (version 20230121) (generator eeschema)\n'
               f'(uuid {uid("sheet")})\n(paper {q(paper)})\n'
               f'(title_block (title {q(title)}) (date "2026-11-19") (rev "A") '
               f'(comment 1 "12 V 20 W solar street light, SC95F8523 control"))\n'
               f'(lib_symbols\n{libs})\n{body}\n)\n')
        open(fn, 'w').write(txt)


PWR_COUNTER = [0]


def expected_netlist():
    """{(ref, pin): net} for all on-sheet parts, used by verify.py."""
    exp = {}
    for _, _, comps, _ in SHEETS:
        for c in comps:
            if c.lib.startswith('power:') or not c.board:
                continue   # off-board parts are excluded from the netlist by KiCad
            for num, net in c.pins.items():
                if net != '~':
                    exp[(c.ref, num)] = net
    return exp


def main():
    sheet_uuids = [uid('sheetref') for _ in SHEETS]
    root_items = []
    for i, (fn, name, comps, notes) in enumerate(SHEETS):
        sw = SheetWriter(f'/{ROOT_UUID}/{sheet_uuids[i]}')
        for c in comps:
            c.x, c.y = snap(c.x), snap(c.y)
            sw.component(c)
        for (x, y, s, size) in notes:
            sw.text(x, y, s, size)
        sw.write(os.path.join(HERE, f'{fn}.kicad_sch'), name, str(i + 2))
        x = 30.48 + i * 60.96
        root_items.append(
            f'(sheet (at {f(x)} 60.96) (size 45.72 25.4) (fields_autoplaced)\n'
            f'  (stroke (width 0.1524) (type solid)) (fill (color 0 0 0 0.0000))\n'
            f'  (uuid {sheet_uuids[i]})\n'
            f'  (property "Sheetname" {q(f"{i + 1} {name}")} (at {f(x)} 60.2484 0) '
            f'(effects (font (size 1.27 1.27)) (justify left bottom)))\n'
            f'  (property "Sheetfile" {q(fn + ".kicad_sch")} (at {f(x)} 86.9446 0) '
            f'(effects (font (size 1.27 1.27)) (justify left top)))\n'
            f'  (instances (project {q(PROJECT)} (path {q("/" + ROOT_UUID)} (page {q(str(i + 2))}))))\n)')
    notes = (
        '12 V 20 W solar street light, SC95F8523 version\n\n'
        'Sheet 1: shared power stage, one half-bridge + one inductor:\n'
        '         day = MPPT buck (panel -> battery), night = boost (battery -> LED bus)\n'
        'Sheet 2: LED output (12 LEDs at 0.565 A on VBUS, disconnect, current sense)\n'
        'Sheet 3: SC95F8523, gate-drive supply, L78L05 5 V rail, connectors, NTCs\n'
        'Sheet 4: EG2132 gate driver, current sense, fault comparators\n\n'
        'Nets connect by global label and power symbol. Generated by generate.py;\n'
        'verify.py checks the exported netlist against the design table.\n'
        'Design notes: ../DESIGN.md and ../SC95F8523.md')
    root = (f'(kicad_sch (version 20230121) (generator eeschema)\n'
            f'(uuid {ROOT_UUID})\n(paper "A4")\n'
            f'(title_block (title "12 V 20 W solar street light") (date "2026-11-19") (rev "A") '
            f'(comment 1 "SC95F8523 control, MPPT charger + boost LED driver"))\n'
            f'(lib_symbols)\n'
            f'(text {q(notes)} (at 30.48 101.6 0) (effects (font (size 1.524 1.524)) (justify left top)) '
            f'(uuid {uid("t")}))\n'
            + '\n'.join(root_items) +
            '\n(sheet_instances (path "/" (page "1")))\n)\n')
    open(os.path.join(HERE, f'{PROJECT}.kicad_sch'), 'w').write(root)

    # custom symbol library + table
    lib = '(kicad_symbol_lib (version 20220914) (generator kicad_symbol_editor)\n'
    lib += '\n'.join(CUSTOM.values()) + '\n)\n'
    open(os.path.join(HERE, 'solar_light.kicad_sym'), 'w').write(lib)
    open(os.path.join(HERE, 'sym-lib-table'), 'w').write(
        '(sym_lib_table\n  (lib (name "solar_light")(type "KiCad")(uri "${KIPRJMOD}/solar_light.kicad_sym")'
        '(options "")(descr "Custom symbols for the solar street light"))\n)\n')
    # project file from KiCad's default template
    tpl = '/usr/share/kicad/template/kicad.kicad_pro'
    pro = json.load(open(tpl)) if os.path.exists(tpl) else {}
    pro.setdefault('meta', {})['filename'] = f'{PROJECT}.kicad_pro'
    pro['sheets'] = [[ROOT_UUID, '']] + [[u, f'{i + 1} {SHEETS[i][1]}'] for i, u in enumerate(sheet_uuids)]
    json.dump(pro, open(os.path.join(HERE, f'{PROJECT}.kicad_pro'), 'w'), indent=2)
    json.dump({f'{k[0]}.{k[1]}': v for k, v in expected_netlist().items()},
              open(os.path.join(HERE, 'expected_nets.json'), 'w'), indent=1, sort_keys=True)
    print('wrote', len(SHEETS), 'sheets,', sum(len(s[2]) for s in SHEETS), 'symbol units')


if __name__ == '__main__':
    main()
