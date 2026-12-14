/* Included only in temporary, small correctness builds. Each invocation runs
 * one case in a fresh process. Case zero leaves TSVC initialization intact. */
#include <stdint.h>
#define TSVC_CHECK_BUILD 1

static unsigned tsvc_case;
static unsigned tsvc_applied_case;
static uint32_t tsvc_rng;
extern real_t tsvc_last_scalar;

static uint32_t tsvc_next(void) {
    /* xorshift32, independent of the host's rand() implementation. */
    tsvc_rng ^= tsvc_rng << 13;
    tsvc_rng ^= tsvc_rng >> 17;
    tsvc_rng ^= tsvc_rng << 5;
    return tsvc_rng;
}

static real_t tsvc_value(void) {
    /* Exactly representable signed values, including zero. */
    return ((int)(tsvc_next() % 257) - 128) / 256.0f;
}

static void tsvc_setup_case(unsigned id, int *ip) {
    tsvc_case = id;
    if (!id) return;
    tsvc_rng = UINT32_C(0x9e3779b9) * id;
    /* Shuffle the original permutation within each block of five. This
     * preserves uniqueness and keeps s4116's first 40 indices below 40. */
    for (int base = 0; base < LEN_1D; base += 5) {
        for (int i = 4; i > 0; --i) {
            int j = tsvc_next() % (i + 1);
            int tmp = ip[base + i];
            ip[base + i] = ip[base + j];
            ip[base + j] = tmp;
        }
    }
    /* xx still points to its original allocation here. Some kernels later
     * redirect it into another array before calling initialise_arrays. */
    for (int i = 0; i < LEN_1D; ++i) xx[i] = tsvc_value();
}

static int tsvc_initialise_case(const char *name) {
    int result = initialise_arrays(name);
    if (!tsvc_case) return result;
    for (int i = 0; i < LEN_1D; ++i) {
        a[i] = tsvc_value();
        b[i] = tsvc_value();
        c[i] = tsvc_value();
        d[i] = tsvc_value();
        e[i] = tsvc_value();
        x[i] = tsvc_value();
        indx[i] = 1 + tsvc_next() % 4;
    }
    for (int i = 0; i < LEN_2D; ++i) {
        for (int j = 0; j < LEN_2D; ++j) {
            flat_2d_array[i * LEN_2D + j] = tsvc_value();
            aa[i][j] = tsvc_value();
            bb[i][j] = tsvc_value();
            cc[i][j] = tsvc_value();
            tt[i][j] = tsvc_value();
        }
    }
    if (!strcmp(name, "s481")) {
        /* Negative d terminates the process before a result is produced. */
        for (int i = 0; i < LEN_1D; ++i) d[i] = ABS(d[i]);
    } else if (!strcmp(name, "s232")) {
        /* Keep the repeated square plus bb inside [-0.5, 0.5]. */
        for (int i = 0; i < LEN_2D; ++i)
            for (int j = 0; j < LEN_2D; ++j) bb[i][j] *= 0.5f;
    } else if (!strcmp(name, "s312")) {
        /* A long product of small factors would always underflow to zero. */
        for (int i = 0; i < LEN_1D; ++i) a[i] = 1.0f + a[i] / 8;
    } else if (!strcmp(name, "s272") || !strcmp(name, "s332")) {
        /* Exercise both sides of the threshold argument (1.0). */
        real_t *values = !strcmp(name, "s272") ? e : a;
        for (int i = 0; i < LEN_1D; ++i) values[i] += 1.0f;
    }
    tsvc_applied_case = tsvc_case;
    return result;
}
