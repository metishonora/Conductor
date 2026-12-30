#include <stdbool.h>
#include <stdint.h>

/* User Code */
bool automatic_lights(uint8_t mode, bool expired) {
    return (mode == 7U) && !expired;
}
