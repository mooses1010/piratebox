#!/bin/bash
# The keypad's software is part of the LCD update now (docs/TOUCH-PANEL.md section 7).
exec bash "$(dirname "${BASH_SOURCE[0]}")/update_lcd.sh" "$@"
