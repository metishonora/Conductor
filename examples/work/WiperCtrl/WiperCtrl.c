#include <stdbool.h>
bool can_stop_wiper(bool switch_off, bool at_park) {
    return switch_off && at_park;
}
