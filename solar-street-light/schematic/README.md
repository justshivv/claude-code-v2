# Schematic renders

PNG renders of the four KiCad sheets, and `schematic.pdf` (all five pages,
root included). The source is the KiCad project in `../kicad/`; these files
are exported from it:

```
kicad-cli sch export pdf -o schematic.pdf ../kicad/solar_light.kicad_sch
pdftoppm -r 150 -png -f 2 -l 2 -singlefile schematic.pdf sheet1_charger   # pages 3-5 likewise
```

| File | Sheet |
|---|---|
| `sheet1_charger.png` | Shared power stage (MPPT buck by day, LED boost by night) |
| `sheet2_led_driver.png` | LED output |
| `sheet3_controller.png` | SC95F8523, gate-drive and 5 V supplies, connectors |
| `sheet4_drivers.png` | EG2132 gate driver, current sense, fault comparators |
