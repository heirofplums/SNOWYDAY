"""End-of-track fixes in the BB (HiFi core) codec images.

Addresses are in the BB view (base 0 = AP 0x01000000). Each item: (address, original bytes, new bytes).
Adapted from echo-nano-gapless (MIT), including patch_s76_wav_tail.s.
License in build/THIRD-PARTY-NOTICES.txt. V3 uses a different FLAC decoder.
"""
PATCHES = {
    # s78 FLAC: the post-decode check discarded the block reaching total.
    # Return success for a positive decode. Move bounds checking ahead of
    # copying, so split blocks can still finish and padding never reaches PCM.
    # 0x2bbe: when total=0 (unknown), use decoder EOF without a sample cap.
    78: [(0x2bbc, '3548d0e90a12d0e90630c91a72eb0000dfdb',
          'e7e7d0e906ce5cea0e0c3ef482adfef770bd'),
         # parser (STREAMINFO): the 36-bit total_samples read as 32+4 lost bits 4..7.
         (0x39fe, '2021', '1021'),          # movs r1,#0x20 -> movs r1,#0x10
         (0x3a06, '00010021', '010b0005'),  # high = first16 >> 12, low = first16 << 20
         (0x3a0e, '0421', '1421'),          # movs r1,#4    -> movs r1,#20
         # SNOWYDAY V3: count only valid samples before copying the final block.
         # The function at 0x4564 has saved lr and cleared r9. Its original
         # cursor advance branches to the space behind two shortened diagnostics.
         (0x4610, '521943ebe573', 'fef7d5ba00bf'),  # b.w 0x2bbe; nop
         # 0x16ae: remaining = uint64(STREAMINFO.total) - decoded position (r3:r2)
         # On underflow exit. If the high word is clear, r5 = min(r5, remaining).
         (0x16a8, b'###AUDIO_DECODE_OPEN error!###\0\0'.hex(),
          b'OPEN\0\0'.hex() + 'd0e906cebceb020c7eeb030e0fd307d1ac4538bf654603e00000'),
         # 0x16ce: update the source length too (0x3040 splits blocks at 8192).
         # Advance the 64-bit cursor by r5 and resume at 0x4616. If exhausted,
         # return zero via 0x4666 without issuing another PCM copy.
         (0x16c8, b'### channels bigger than 2!###\0\0'.hex(),
          b'CH>2\0\0'.hex() + '256325b1521943eb090302f09dbf002702f0c2bf000000000000')],
    # s76 WAV, FUN_00006368 case 0xC: common tail 0x686a..0x68d7 rewritten (the last partial block is delivered).
    76: [(0x686a, 'd4e985021044c4f81402b4f83412c4f85012b4f83602102806d008280ed0182818bf202815d019e094f83012d4f8400246fa01f10844c4f840020fe094f83012d4f84002491e46fa01f10844c4f8400204e0d4f840020844c4f84002b24276d34749d4f840020968814270d331e6',
          'd4e98502d4f824321b1a38bf00239a4288bf1a468018c4f8140272b1b4f834125143b1fbf6f141b1c4f85012d4f840020844c4f84002fff74cbe00f099b800bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf')],
}
# s78 bit reader = "make sure the bit reader has N bits". When bits are missing it moves the rest of the
# buffer to the start and reads more from the file; at end of file the read returns 0 and the function returned 0
# WITHOUT re-pointing the reader at the moved bytes -> the next subframe reads garbage, "decode_subframe failed",
# and the last frame is lost. It happens when the last frame is shorter than ~257 B (LPC asks for 0x809 bits of
# lookahead): tracks that end in silence, a fade or a tone.
# Patch: at EOF take the path that re-points the reader (0 new bytes) and return the number of new bytes (0 at EOF,
# as before; the only caller that tests the return value is the frame reader, which compares it with 0).
PATCHES_FLAC_LAST_FRAME = {
    78: [(0x3c9c, 'dcbf0020bde8f081', 'd8bf0020804600bf'),   # itt le; movle r0,#0; pople.w {..pc} -> it le; movle r0,#0; mov r8,r0; nop
         (0x3cc8, '0120', '4046'),                         # movs r0,#1 -> mov r0,r8 (number of new bytes)
         # decoder (frame sync search + header) only tries a sync when at least 32 bytes are left; a last
         # frame shorter than 32 B (digital silence: CONSTANT subframes, ~16 B at 16-bit stereo) is skipped ->
         # "end of file" and the frame is lost. The frame header is at most 16 B and is checked by its CRC-8.
         (0x422c, '2028', '0a28')],                        # cmp r0,#0x20 -> cmp r0,#10
}
BB_AP_BASE = 0x01000000
