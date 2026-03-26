"""
╔══════════════════════════════════════════════════════════════╗
║           AIDEN'S PAD — XIAO RP2040 FIRMWARE                ║
║         Verified from aiden_s_pad.kicad_pcb netlist          ║
╠══════════════════════════════════════════════════════════════╣
║  PHYSICAL LAYOUT                                             ║
║                                                              ║
║              [ SW1 MODE ]                                    ║
║      [ SW2 L ] [ SW3 BTM ] [ SW4 R ]                        ║
║                                                              ║
║  SW6 = Encoder push button                                   ║
║  Encoder A=D0, B=D1                                          ║
║                                                              ║
║  LED pixel order (NeoPixel chain from D6):                   ║
║    pixel[0] = D4  → near SW4 (RIGHT key)                    ║
║    pixel[1] = D3  → near SW3 (BOTTOM key)                   ║
║    pixel[2] = D1  → near SW1 (MODE/TOP key)                 ║
║    pixel[3] = D2  → near SW2 (LEFT key)                     ║
╠══════════════════════════════════════════════════════════════╣
║  PIN MAP (verified from KiCad netlist)                       ║
║  D0  PA02   Encoder A                                        ║
║  D1  PA4    Encoder B                                        ║
║  D2  PA10   SW1 MODE button → GND                           ║
║  D3  PA11   SW6 encoder push S1 → GND                       ║
║  D4  PA8    OLED SDA                                         ║
║  D5  PA9    OLED SCL                                         ║
║  D6  PB08   LED chain DIN  (D4→D3→D1→D2)                   ║
║  D7  PB09   SW2 LEFT → GND                                  ║
║  D8  PA7    SW3 BOTTOM → GND                                 ║
║  D9  PA5    SW4 RIGHT → GND                                  ║
║  3V3        OLED VCC                                         ║
║  5V         SK6812 VDD                                       ║
╠══════════════════════════════════════════════════════════════╣
║  CircuitPython libraries needed in /lib:                     ║
║    adafruit_hid  adafruit_debouncer  adafruit_neopixel       ║
║    adafruit_display_text  adafruit_displayio_ssd1306         ║
║    rotaryio  (built in to CircuitPython)                     ║
╚══════════════════════════════════════════════════════════════╝
"""

import board
import busio
import displayio
import rotaryio
import neopixel
import usb_hid
import time
import math

from digitalio import DigitalInOut, Direction, Pull
from adafruit_debouncer import Debouncer
from adafruit_hid.keyboard import Keyboard
from adafruit_hid.keycode import Keycode
from adafruit_hid.consumer_control import ConsumerControl
from adafruit_hid.consumer_control_code import ConsumerControlCode
from adafruit_display_text import label
import adafruit_displayio_ssd1306
import terminalio


# ══════════════════════════════════════════════
# VERIFIED PIN DEFINITIONS
# ══════════════════════════════════════════════

ENC_A_PIN    = board.D0    # PA02  Encoder A
ENC_B_PIN    = board.D1    # PA4   Encoder B
ENC_BTN_PIN  = board.D3    # PA11  Encoder push (SW6 S1)

MODE_BTN_PIN = board.D2    # PA10  SW1 TOP — in-mode action
SW2_PIN      = board.D7    # PB09  SW2 LEFT
SW3_PIN      = board.D8    # PA7   SW3 BOTTOM
SW4_PIN      = board.D9    # PA5   SW4 RIGHT

NEOPIXEL_PIN = board.D6    # PB08  SK6812 chain DIN
NUM_PIXELS   = 4

OLED_SDA    = board.D4     # PA8 / SDA
OLED_SCL    = board.D5     # PA9 / SCL
OLED_WIDTH  = 128
OLED_HEIGHT = 32
OLED_ADDR   = 0x3C

# LED index aliases — pixel position in the chain
LED_RIGHT  = 0   # D4, near SW4
LED_BOTTOM = 1   # D3, near SW3
LED_MODE   = 2   # D1, near SW1
LED_LEFT   = 3   # D2, near SW2


# ══════════════════════════════════════════════
# HID
# ══════════════════════════════════════════════
kbd = Keyboard(usb_hid.devices)
cc  = ConsumerControl(usb_hid.devices)


# ══════════════════════════════════════════════
# NEOPIXELS (SK6812 = GRB)
# ══════════════════════════════════════════════
pixels = neopixel.NeoPixel(
    NEOPIXEL_PIN, NUM_PIXELS,
    brightness=0.3, auto_write=False, pixel_order=neopixel.GRB
)


# ══════════════════════════════════════════════
# OLED  (SSD1306 128x32)
# ══════════════════════════════════════════════
displayio.release_displays()
i2c = busio.I2C(OLED_SCL, OLED_SDA)
display_bus = displayio.I2CDisplay(i2c, device_address=OLED_ADDR)
display = adafruit_displayio_ssd1306.SSD1306(
    display_bus, width=OLED_WIDTH, height=OLED_HEIGHT
)


def make_oled(top, bottom=""):
    g = displayio.Group()
    bg = displayio.Bitmap(OLED_WIDTH, OLED_HEIGHT, 1)
    pal = displayio.Palette(1)
    pal[0] = 0x000000
    g.append(displayio.TileGrid(bg, pixel_shader=pal))
    g.append(label.Label(terminalio.FONT, text=top,    color=0xFFFFFF, scale=2, x=2, y=10))
    if bottom:
        g.append(label.Label(terminalio.FONT, text=bottom, color=0xAAAAAA, scale=1, x=2, y=25))
    return g


def oled_show(sub=""):
    display.show(make_oled(MODE_NAMES[current_mode], sub))


# ══════════════════════════════════════════════
# BUTTONS
# ══════════════════════════════════════════════
def make_btn(pin):
    io = DigitalInOut(pin)
    io.direction = Direction.INPUT
    io.pull = Pull.UP
    return Debouncer(io)


mode_btn = make_btn(MODE_BTN_PIN)
enc_btn  = make_btn(ENC_BTN_PIN)
sw2      = make_btn(SW2_PIN)
sw3      = make_btn(SW3_PIN)
sw4      = make_btn(SW4_PIN)
all_buttons = [mode_btn, enc_btn, sw2, sw3, sw4]


# ══════════════════════════════════════════════
# ENCODER
# ══════════════════════════════════════════════
encoder      = rotaryio.IncrementalEncoder(ENC_A_PIN, ENC_B_PIN)
last_enc_pos = encoder.position


# ══════════════════════════════════════════════
# STATE
# ══════════════════════════════════════════════
MODE_VOLUME  = 0
MODE_RGB     = 1
MODE_MUSIC   = 2
MODE_DISCORD = 3
MODE_NAMES   = ["VOLUME", "RGB", "MUSIC", "DISCORD"]

current_mode = MODE_VOLUME

# RGB
rgb_brightness  = 0.3
rgb_effect      = 0       # 0=Solid 1=Breathe 2=Rainbow 3=Chase
rgb_color_index = 0
rgb_enabled     = True
rgb_tick        = 0
RGB_COLORS = [
    (255,   0,   0),
    (  0, 255,   0),
    (  0,   0, 255),
    (255, 128,   0),
    (128,   0, 255),
    (  0, 255, 255),
    (255, 255,   0),
    (255, 255, 255),
]
RGB_EFFECT_NAMES = ["Solid", "Breathe", "Rainbow", "Chase"]

# Discord
discord_muted    = False
discord_deafened = False
discord_in_call  = False

# Animation
anim_tick = 0

# Encoder long-press tracking
ENC_LONG_S     = 0.6
enc_held_at    = None
enc_long_fired = False


# ══════════════════════════════════════════════
# COLOUR HELPERS
# ══════════════════════════════════════════════
def dim(brightness, r, g, b):
    return (int(r * brightness), int(g * brightness), int(b * brightness))


def wheel(pos):
    pos = pos % 256
    if pos < 85:
        return (255 - pos * 3, pos * 3, 0)
    elif pos < 170:
        pos -= 85
        return (0, 255 - pos * 3, pos * 3)
    else:
        pos -= 170
        return (pos * 3, 0, 255 - pos * 3)


def fill(r, g, b):
    for i in range(NUM_PIXELS):
        pixels[i] = (r, g, b)
    pixels.show()


# ══════════════════════════════════════════════
# LED RENDER
# ══════════════════════════════════════════════
def render_leds():
    global anim_tick, rgb_tick
    anim_tick = (anim_tick + 1) % 512

    if current_mode == MODE_VOLUME:
        # Soft teal glow — all keys
        fill(*dim(0.18, 0, 200, 180))

    elif current_mode == MODE_RGB:
        rgb_tick = (rgb_tick + 1) % 256

        if not rgb_enabled:
            fill(0, 0, 0)
            return

        base = RGB_COLORS[rgb_color_index % len(RGB_COLORS)]

        if rgb_effect == 0:   # Solid
            fill(*dim(rgb_brightness, *base))

        elif rgb_effect == 1:  # Breathe
            b = (math.sin(rgb_tick * 0.05) + 1) / 2
            fill(*dim(rgb_brightness * b, *base))

        elif rgb_effect == 2:  # Rainbow
            for i in range(NUM_PIXELS):
                r, g, b = wheel((rgb_tick + i * 64) % 256)
                pixels[i] = dim(rgb_brightness, r, g, b)
            pixels.show()

        elif rgb_effect == 3:  # Chase
            active = (rgb_tick // 16) % NUM_PIXELS
            for i in range(NUM_PIXELS):
                pixels[i] = dim(rgb_brightness, *base) if i == active else (0, 0, 0)
            pixels.show()

    elif current_mode == MODE_MUSIC:
        # Breathing cyan pulse
        b = (math.sin(anim_tick * 0.025) + 1) / 2
        fill(*dim(b * 0.55, 0, 180, 255))

    elif current_mode == MODE_DISCORD:
        if discord_deafened:
            # Dim solid red — deafened overrides everything
            fill(*dim(0.12, 255, 0, 0))
        elif discord_muted:
            # Pulsing red — muted but not deafened
            pulse = (math.sin(anim_tick * 0.06) + 1) / 2
            bright = 0.3 + pulse * 0.3
            pixels[LED_MODE]   = dim(bright, 255, 0, 0)
            pixels[LED_LEFT]   = dim(0.2, 255, 0, 0)
            pixels[LED_BOTTOM] = dim(0.2, 255, 0, 0)
            pixels[LED_RIGHT]  = dim(0.2, 255, 0, 0)
            pixels.show()
        elif discord_in_call:
            # Blue — in call, mic live
            fill(*dim(0.3, 0, 80, 255))
        else:
            # Green — mic live, no call
            fill(*dim(0.28, 0, 255, 80))


# ══════════════════════════════════════════════
# ENCODER HANDLER
# ══════════════════════════════════════════════
def handle_encoder(delta):
    global rgb_brightness
    d = abs(delta)
    up = delta > 0

    if current_mode == MODE_VOLUME:
        code = ConsumerControlCode.VOLUME_INCREMENT if up else ConsumerControlCode.VOLUME_DECREMENT
        for _ in range(d):
            cc.send(code)

    elif current_mode == MODE_RGB:
        rgb_brightness = max(0.05, min(1.0, rgb_brightness + delta * 0.05))
        oled_show(f"Bright {int(rgb_brightness * 100)}%")

    elif current_mode == MODE_MUSIC:
        if up:
            kbd.press(Keycode.SHIFT, Keycode.RIGHT_ARROW)
        else:
            kbd.press(Keycode.SHIFT, Keycode.LEFT_ARROW)
        time.sleep(0.05)
        kbd.release_all()

    elif current_mode == MODE_DISCORD:
        code = ConsumerControlCode.VOLUME_INCREMENT if up else ConsumerControlCode.VOLUME_DECREMENT
        for _ in range(d):
            cc.send(code)


# ══════════════════════════════════════════════
# BUTTON ACTIONS
# ══════════════════════════════════════════════

def tap(*keys):
    for k in keys:
        kbd.press(k)
    time.sleep(0.05)
    kbd.release_all()


def handle_enc_short():
    """Encoder short tap — per-mode action."""
    global discord_muted, rgb_enabled
    if current_mode == MODE_VOLUME:
        cc.send(ConsumerControlCode.MUTE)
        oled_show("Muted!")
    elif current_mode == MODE_RGB:
        rgb_enabled = not rgb_enabled
        oled_show("ON" if rgb_enabled else "OFF")
    elif current_mode == MODE_MUSIC:
        cc.send(ConsumerControlCode.PLAY_PAUSE)
        oled_show("Play/Pause")
    elif current_mode == MODE_DISCORD:
        discord_muted = not discord_muted
        tap(Keycode.CONTROL, Keycode.SHIFT, Keycode.M)
        oled_show("Muted" if discord_muted else "Live")


def handle_mode_btn():
    """SW1 TOP key — in-mode action."""
    global rgb_effect, discord_muted
    if current_mode == MODE_VOLUME:
        cc.send(ConsumerControlCode.PLAY_PAUSE)
        oled_show("Play/Pause")
    elif current_mode == MODE_RGB:
        rgb_effect = (rgb_effect + 1) % 4
        oled_show(f"FX:{RGB_EFFECT_NAMES[rgb_effect]}")
    elif current_mode == MODE_MUSIC:
        tap(Keycode.CONTROL, Keycode.R)
        oled_show("Repeat")
    elif current_mode == MODE_DISCORD:
        discord_muted = not discord_muted
        tap(Keycode.CONTROL, Keycode.SHIFT, Keycode.M)
        oled_show("Muted" if discord_muted else "Live")


def handle_sw2():
    """SW2 LEFT key."""
    global rgb_color_index, discord_deafened
    if current_mode == MODE_VOLUME:
        cc.send(ConsumerControlCode.SCAN_PREVIOUS_TRACK)
        oled_show("Prev")
    elif current_mode == MODE_RGB:
        rgb_color_index = (rgb_color_index - 1) % len(RGB_COLORS)
        oled_show(f"Colour {rgb_color_index + 1}")
    elif current_mode == MODE_MUSIC:
        tap(Keycode.CONTROL, Keycode.S)
        oled_show("Shuffle")
    elif current_mode == MODE_DISCORD:
        discord_deafened = not discord_deafened
        tap(Keycode.CONTROL, Keycode.SHIFT, Keycode.D)
        oled_show("Deafened" if discord_deafened else "Undeafened")


def handle_sw3():
    """SW3 BOTTOM key."""
    global rgb_color_index, discord_in_call
    if current_mode == MODE_VOLUME:
        cc.send(ConsumerControlCode.SCAN_NEXT_TRACK)
        oled_show("Next")
    elif current_mode == MODE_RGB:
        rgb_color_index = (rgb_color_index + 1) % len(RGB_COLORS)
        oled_show(f"Colour {rgb_color_index + 1}")
    elif current_mode == MODE_MUSIC:
        tap(Keycode.ALT, Keycode.SHIFT, Keycode.B)   # Spotify: like song
        oled_show("Liked!")
    elif current_mode == MODE_DISCORD:
        discord_in_call = not discord_in_call
        if not discord_in_call:
            tap(Keycode.CONTROL, Keycode.SHIFT, Keycode.H)  # Discord: hang up
            oled_show("Left Call")
        else:
            oled_show("In Call")


def handle_sw4():
    """SW4 RIGHT key."""
    global rgb_enabled, discord_muted
    if current_mode == MODE_VOLUME:
        cc.send(ConsumerControlCode.SCAN_NEXT_TRACK)
        oled_show("Next")
    elif current_mode == MODE_RGB:
        rgb_enabled = not rgb_enabled
        oled_show("RGB ON" if rgb_enabled else "RGB OFF")
    elif current_mode == MODE_MUSIC:
        tap(Keycode.CONTROL, Keycode.RIGHT_ARROW)   # skip fwd in many players
        oled_show("Skip fwd")
    elif current_mode == MODE_DISCORD:
        discord_muted = not discord_muted
        tap(Keycode.CONTROL, Keycode.SHIFT, Keycode.M)
        oled_show("PTT/Mute")


def cycle_mode():
    global current_mode
    current_mode = (current_mode + 1) % 4
    oled_show()


# ══════════════════════════════════════════════
# STARTUP SEQUENCE
# ══════════════════════════════════════════════
oled_show("Ready!")
for step in range(56):
    for i in range(NUM_PIXELS):
        r, g, b = wheel((step * 5 + i * 64) % 256)
        pixels[i] = dim(0.35, r, g, b)
    pixels.show()
    time.sleep(0.012)
oled_show()


# ══════════════════════════════════════════════
# MAIN LOOP  (~100 Hz)
# ══════════════════════════════════════════════
while True:

    # Poll debouncers
    for btn in all_buttons:
        btn.update()

    # ── Encoder button: short tap = action, long hold = mode cycle ──
    if enc_btn.fell:
        enc_held_at    = time.monotonic()
        enc_long_fired = False

    if enc_btn.rose:
        if enc_held_at is not None and not enc_long_fired:
            handle_enc_short()
        enc_held_at    = None
        enc_long_fired = False

    if (enc_held_at is not None and not enc_long_fired and
            (time.monotonic() - enc_held_at) >= ENC_LONG_S):
        cycle_mode()
        enc_long_fired = True

    # ── SW1 MODE button (top key) ──
    if mode_btn.fell:
        handle_mode_btn()

    # ── Action keys ──
    if sw2.fell:
        handle_sw2()
    if sw3.fell:
        handle_sw3()
    if sw4.fell:
        handle_sw4()

    # ── Encoder rotation ──
    pos = encoder.position
    delta = pos - last_enc_pos
    if delta:
        handle_encoder(delta)
        last_enc_pos = pos

    # ── LED render ──
    render_leds()

    time.sleep(0.01)
