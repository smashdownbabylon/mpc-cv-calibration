// CV Calibration tile — replacement entries for the two x8-sret functions (AArch64).
// Fast path: any ID other than CVT_ID tail-jumps to the original through its trampoline
// with all registers untouched (0x1bed7c0 is called ~290k times per layout load).
#define CVT_ID 0x2BCA
#define SLOT_I2N  0
#define SLOT_ICON 1

    .text
    .p2align 4
// juce::String id_to_name(int id)   [orig 0x1bed7c0; result constructed at x8]
    .global cvt_id_to_name
    .hidden cvt_id_to_name
    .type cvt_id_to_name, %function
cvt_id_to_name:
    .cfi_startproc
    mov w16, #CVT_ID
    cmp w0, w16
    b.eq 1f
    adrp x16, cvm_tramp_tab
    add x16, x16, :lo12:cvm_tramp_tab
    ldr x16, [x16, #8*SLOT_I2N]
    br x16
1:  stp x29, x30, [sp, #-32]!
    .cfi_def_cfa_offset 32
    .cfi_offset x29, -32
    .cfi_offset x30, -24
    mov x29, sp
    str x8, [sp, #16]
    mov x0, x8                          // juce::String(const char*) at 0x108e5e4: x0=this, x1=utf8
    adrp x1, cvt_name
    add x1, x1, :lo12:cvt_name
    adrp x16, cvt_fn_string_ctor
    ldr x16, [x16, :lo12:cvt_fn_string_ctor]
    blr x16
    ldr x0, [sp, #16]
    ldp x29, x30, [sp], #32
    .cfi_def_cfa_offset 0
    .cfi_restore x29
    .cfi_restore x30
    ret
    .cfi_endproc
    .size cvt_id_to_name, . - cvt_id_to_name

    .p2align 4
// juce::Image icon_for(int id)   [orig 0x3a3c4c0; result at x8]
    .global cvt_icon_for
    .hidden cvt_icon_for
    .type cvt_icon_for, %function
cvt_icon_for:
    .cfi_startproc
    mov w16, #CVT_ID
    cmp w0, w16
    b.eq 1f
    adrp x16, cvm_tramp_tab
    add x16, x16, :lo12:cvm_tramp_tab
    ldr x16, [x16, #8*SLOT_ICON]
    br x16
1:  stp x29, x30, [sp, #-32]!
    .cfi_def_cfa_offset 32
    .cfi_offset x29, -32
    .cfi_offset x30, -24
    mov x29, sp
    str x8, [sp, #16]                   // x8 stays the sret pointer for the cache call
    adrp x0, cvt_icon_png               // ImageCache::getFromMemory(data,size) at 0x11bd880
    add x0, x0, :lo12:cvt_icon_png
    adrp x1, cvt_icon_len
    ldr w1, [x1, :lo12:cvt_icon_len]
    adrp x16, cvt_fn_imagecache
    ldr x16, [x16, :lo12:cvt_fn_imagecache]
    blr x16
    ldr x0, [sp, #16]
    ldp x29, x30, [sp], #32
    .cfi_def_cfa_offset 0
    .cfi_restore x29
    .cfi_restore x30
    ret
    .cfi_endproc
    .size cvt_icon_for, . - cvt_icon_for

    .section .note.GNU-stack,"",%progbits
