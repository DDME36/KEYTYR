"""Plan physical reattacks without changing recorded MIDI note events."""
from collections import defaultdict


def plan_releases(contacts,t0,t1):
    groups = defaultdict(list)
    for c in contacts:
        groups[c['keyId']].append(c)
    repeats = []
    for key, notes in groups.items():
        notes.sort(key=lambda c:c['phases']['hold'][0])
        for a,b in zip(notes,notes[1:]):
            on1,off1 = a['phases']['hold']; on2 = b['phases']['hold'][0]
            if not t0+.15 < on2 < t1-.1 or not .12 <= on2-on1 <= .55 or on2-off1 >= .07:
                continue
            span = min(.09, (on2-on1)*.4)
            start,top,press = on2-span,on2-span*.5,on2-span*.34
            a['phases']['hold'][1] = start
            a['phases']['release'] = [start,top]
            b['phases']['press'][0] = press
            b['phases']['approach'] = [top,press]
            repeats.append(dict(key=key,previous=a['noteId'],next=b['noteId'],strike=on2,start=start,top=top,press=press,
                                earlyReleaseMs=max(0,off1-start)*1000))
    return repeats
