#include <stdbool.h>
bool lock_requested(unsigned int valid_frames) {
    return valid_frames >= 3U;
}
