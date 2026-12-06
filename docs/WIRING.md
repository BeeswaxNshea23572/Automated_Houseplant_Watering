# Wiring: as built

The bench build so far, with the soil sensor and DHT22 tested and working on USB power.
The 12 V side (DC jack and pump test) is still waiting on the power adapter.

![Bench wiring: GIGA R1, breadboard, DHT22, L298N, soil sensor and pump](images/wiring-photo-bench.jpg)

In this photo the GIGA is turned so its **USB ports point up**. That puts the
**power and analog header down the left edge** (3V3, GND, A0) and the **digital
header down the right edge** (pins 9, 8 and 2). The build deck's maps show the
board with the USB ports on the left instead; the pin names are the same.

## Connections

| From | To | Status |
|---|---|---|
| GIGA 3V3 | breadboard + rail (red) | tested: sensors powered |
| GIGA GND | breadboard − rail (blue) | tested: sensors powered |
| Soil sensor VCC / GND | + rail / − rail | tested |
| Soil sensor AOUT | GIGA A0 | tested: 855 in air, 317 in water |
| DHT22 (AM2302) + / − | + rail / − rail | tested |
| DHT22 out | GIGA pin 2 | tested: ~20.7 °C, ~45 % |
| L298N IN1 / IN2 | GIGA pin 9 / pin 8 | wired, not yet tested |
| L298N ENA | jumper cap on | wired |
| − rail | L298N GND | wired |
| Pump + / − | L298N OUT1 / OUT2 (crimped spade connectors) | wired, not yet tested |
| DC jack + / − | L298N 12V / GND | waiting on the 12 V adapter |
| L298N 5V, GIGA 5V, GIGA VIN | nothing | — |

## Calibration (this build)

| Soil sensor position | Reading |
|---|---|
| Air | 854–856 |
| Pure water, up to the line | 317 |
| Starting DRY = 317 + 0.6 × (855 − 317) | **640** |

`DRY = 640` is set in `sketches/plant_watering/plant_watering.ino`. Check it
against the plant's soil when it needs water, then adjust: soil staying too wet,
raise DRY; getting too dry, lower DRY.

## Before powering up the pump

1. Wire the DC jack (build deck Step 17) and its two wires to the L298N (Step 18).
2. Check every wire against the table in build deck Step 21.
3. Run `sketches/pump_test` with USB first, then plug the 12 V adapter into the wall.
