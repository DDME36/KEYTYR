"""One profile per process, shared by Studio's MIDI analyzer and the bake worker."""
import os

# The November own_gen pipeline is the default. The December experiments are
# still available to the lab without changing saved performances or hand skins.
LOOKAHEAD = os.environ.get('KEYTYR_HAND_ENGINE', 'classic').strip().lower() == 'lookahead'


def touch_style():
    return os.environ.get('KEYTYR_TOUCH') or ('natural' if LOOKAHEAD else 'off')
