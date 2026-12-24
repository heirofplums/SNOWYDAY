"""Assemble V3 animation routines once and check all C relocation sites."""


def generate(stock, emit, line):
    import boot
    import external_boot
    import firmware
    import saver_runtime

    def fresh():
        return firmware.Image(stock.d), []

    def check(image, addr, expected):
        offset = image.region(0, addr)[0]
        expected = bytes.fromhex(expected)
        if image.d[offset:offset+len(expected)] != expected:
            raise ValueError(f'Animation relocation moved at {addr:#x}')

    image, changes = fresh()
    boot.install_mono_renderer(image, changes)
    emit('anim_renderer', image, changes)

    image, changes = fresh()
    boot.apply_shutdown(image, 240, 2, changes, 25)
    check(image, 0x0306508a, '40f2f004 40f20205 40f21906')
    emit('anim_shutdown', image, changes)

    image, changes = fresh()
    boot.apply_boot_loop(image, changes, {'replace': True}, {}, 25)
    emit('anim_suppress_logo', image, [c for c in changes if c['kind'] == 'intro_first_frame'])
    emit('anim_empty_intro', image, [c for c in changes if c['kind'] == 'intro_loop'])

    # Different loop shapes have different immediate offsets. Refuse to
    # generate the table if an assembler revision changes those instructions.
    for variant, end in enumerate((0x03050642, 0x03050648, 0x0305064a)):
        image, changes = fresh()
        intro = dict(skip=variant > 0, knob=variant == 2, key='SELECT')
        boot.apply_boot_loop(image, changes, intro, {}, 25)
        check(image, 0x03050628, 'cd24')
        check(image, end, '40f2ef00')
        if intro['skip']:
            check(image, 0x0305062a, '40f21905')
            check(image, 0x0305031e, '10f0400f')
        else:
            check(image, 0x03050638, '40f21900')
        if intro['knob']:
            check(image, 0x03050332, '0520')
        emit(('anim_plain', 'anim_skip', 'anim_boost')[variant], image, changes)

    image, changes = fresh()
    external_boot.install(image, changes)
    emit('anim_external', image, changes)

    for name, count, buffered in [('still', 1, False), ('loop', 2, False),
                                  ('buffered', 2, True)]:
        image, changes = fresh()
        saver_runtime.install(image, changes, 240, count, 20, 3, buffered)
        check(image, 0x03073116, '0220')
        check(image, 0x03073140, '40f2f000')
        check(image, 0x0307315c, '40f2f101' if count == 1 else '40f2f201')
        check(image, 0x03073164, '40f2f000')
        if count > 1:
            check(image, 0x0307319c, '40f2d071')
        # The fast return at this address is needed only when there is no
        # separately supplied Screen On / Off hook in the input configuration.
        detached = 0x03051328
        if name == 'still':
            emit('anim_saver_no_action', image, [c for c in changes if c['address'] == detached])
        emit('anim_saver_' + name, image, [c for c in changes if c['address'] != detached])
