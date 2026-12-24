/* Name of the backend, and the guest module for the wasm builds. */
    .section .rodata
    .global lab_backend_name
lab_backend_name:
    .asciz NAME
#ifdef GUEST
    .global lab_guest_start, lab_guest_end
    .balign 16
lab_guest_start:
    .incbin GUEST
lab_guest_end:
#endif
    .section .note.GNU-stack,"",@progbits
