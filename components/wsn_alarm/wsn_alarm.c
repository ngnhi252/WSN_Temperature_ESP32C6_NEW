#include "wsn_alarm.h"

void wsn_alarm_init(wsn_alarm_t *a, float low, float high, float hyst)
{
    a->low = low;
    a->high = high;
    a->hyst = hyst;
    a->active = false;
}

bool wsn_alarm_update(wsn_alarm_t *a, float temp_c)
{
    if (!a->active) {
        if (temp_c < a->low || temp_c > a->high) {
            a->active = true;
        }
    } else if (temp_c >= a->low + a->hyst && temp_c <= a->high - a->hyst) {
        a->active = false;
    }
    return a->active;
}
