"""Project artwork for the independent ECHO NANO screensaver."""
from functools import lru_cache

DEFAULT_FPS = 20
DEFAULT_BRIGHTNESS = 3
MAX_FRAMES = 65535 - 240

# Pixel rows from snowyday_logo.png, with the blank top and bottom rows removed.
WORDMARK = (
    '..#####..##...#...###..##....###....####...###..##....##.',
    '.###...#.###..##.##..#.##...####...###..#.###.#.##...#...',
    '.####.....##..####...#.#....##.##..#.#..####...#.##.##...',
    '...####...#.#..###...###.##.#...#.##.#..####..##..#.##...',
    '.....###.##.##.###...###.####...###..#..##.#.###..###....',
    '.##...#####.####.#..##.##.##...###..##.##.###.##.##......',
    '..#####.##...###..###..##.##..###...####..##...#.##......',
)


@lru_cache(maxsize=1)
def default_frames():
    """Replay the saved 20 FPS fade with the centered, double-size logo."""
    # Same 4×4 ordered fade as presetFrame in the editor. Build each level
    # once, keeping every repeated frame and both blank ends of the saved loop.
    ranks = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
    pixels = ['1'] * (128 * 32)
    levels = [''.join(pixels)]
    by_rank = [[] for _ in range(16)]
    for y in range(14):
        for x in range(114):
            if WORDMARK[y // 2][x // 2] == '#':
                col, row = 7 + x, 9 + y
                by_rank[ranks[row % 4][col % 4]].append(row * 128 + col)
    for group in by_rank:
        for index in group:
            pixels[index] = '0'
        levels.append(''.join(pixels))
    fade = tuple(levels[round(i * 16 / 29)] for i in range(30))
    # Each fade already includes a blank frame and a full-brightness frame.
    pause = (levels[0],) * 7
    return pause + fade + (levels[-1],) * 10 + fade[::-1] + pause


def frames_for(project):
    if not project.get('screensaver'):
        return ()
    if 'screensaverFrames' not in project:
        return default_frames()
    if not project['screensaverFrames']:
        raise ValueError('Add a screensaver frame, restore the default animation or turn off Screensaver.')
    return project['screensaverFrames']
