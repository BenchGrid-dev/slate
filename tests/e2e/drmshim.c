// For windows_e2e.py only: a second compositor on a machine whose graphics card has
// no 3D. Mesa then renders in software into "dumb" buffers, which the kernel hands
// out on the card's primary node and not on its render node; wlroots allocates on the
// render node and gets none. Preloaded into the nested compositor, this makes it take
// the primary node, and answers the question libdrm asks to learn whether it is the
// DRM master (it is not: the session's compositor is).
#define _GNU_SOURCE
#include <string.h>

char *drmGetRenderDeviceNameFromFd(int fd) {
	(void)fd;
	return strdup("/dev/dri/card0");
}

// "Am I the master?" is asked by authenticating magic 0 (-EACCES: no). Any other
// magic is the nested compositor authenticating its own second descriptor, which only
// the master could do; dumb buffers need no authentication.
int drmAuthMagic(int fd, unsigned int magic) {
	(void)fd;
	return magic == 0 ? -13 : 0;
}
