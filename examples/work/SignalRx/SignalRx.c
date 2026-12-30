#include <stdbool.h>
#include <stdint.h>

/* Generated from StateChart / WaitForFrame.
 * The input times out on reaching 500 ms without a valid frame. */
bool signal_expired(uint32_t elapsed_ms) {
    return elapsed_ms > 500U;
}
