# DIY Smart Coffee and Espresso Scale

> [!IMPORTANT]
> This MicroPython repository has been retired. The current firmware and setup guides are available in [Nkawu/coffee-scale-firmware-cpp](https://github.com/Nkawu/coffee-scale-firmware-cpp) and its [Wiki](https://github.com/Nkawu/coffee-scale-firmware-cpp/wiki).

This is the legacy firmware for an EzSBC ESP32 Feather remix of Valentin Bersier’s coffee scale. It shows the weight on an OLED, sends readings to a browser over Bluetooth LE, and uses deep sleep to save battery. [Original project](https://github.com/beeb/coffee-scale-app) · [Hosted scale app](https://coffee.beeb.li/)

## What you’ll need

| Item | Details |
| --- | --- |
| Controller | EzSBC ESP32 Feather development board and a USB data cable |
| Weighing hardware | 500 g TAL221 load cell and an HX711 breakout |
| Display and controls | 128 × 32 SSD1306 I²C OLED and two normally open momentary tactile switches |
| Power | A single rechargeable Li-ion or LiPo cell with a 4.2 V charge voltage and a matching JST lead |
| Enclosure | Printed base, weighing platform, 128 × 32 front cover, two display holders, and two button plungers |
| Assembly supplies | Hookup wire, M3 screws and heat-set inserts for the load cell, and M2.6 × 4 mm self-tapping screws for the boards |
| Calibration | A 100 g reference weight |

For the original display, use `esp32_scale_cover_128x32` and print two copies of `esp32_scale_holder_128x32`. The optional `esp32_scale_base_18650` has room for one 18650 cell and takes a pair of 16 × 18.5 mm spring terminals. [Printables files](https://www.printables.com/model/213101-bluetooth-espresso-scale-esp32-feather-based/files)

## Setting up an existing MicroPython build

The scale was tested with **MicroPython 1.13**. The files under `firmware/` are uploaded to the ESP32. Back up existing device files before uploading, and use the 100 g reference weight to calibrate the scale. [Legacy setup Wiki](https://github.com/Nkawu/coffee-scale-firmware/wiki) · [Calibration notes](docs/calibration-2026-12-02.md)

Open the hosted app in a browser that supports Web Bluetooth and connect to **mpy-coffee**. Bluefy was used for testing on iPhone and iPad.

## License

Distributed under the [MIT License](LICENSE).
