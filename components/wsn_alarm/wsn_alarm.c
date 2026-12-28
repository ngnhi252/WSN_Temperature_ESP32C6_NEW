#include "wsn_alarm.h"

void wsn_alarm_init(wsn_alarm_t *a, float low, float high, float hyst)
{
    a->low = low;
    a->high = high;
    a->hyst = hyst;
    a->exceed_count = 0;
    a->active = false;
}

bool wsn_alarm_update(wsn_alarm_t *a, float temp_c)
{
    if (!a->active) {
        if (temp_c < a->low || temp_c > a->high) {
            a->exceed_count++;
            a->active = (a->exceed_count >= WSN_ALARM_CONFIRM_COUNT);
        } else {
            a->exceed_count = 0;
        }
    } else if (temp_c >= a->low + a->hyst && temp_c <= a->high - a->hyst) {
        a->active = false;
        a->exceed_count = 0;
    }
    return a->active;
}
