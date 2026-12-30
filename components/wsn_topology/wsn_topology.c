#include "wsn_topology.h"

/*
 * Cay logic (huong gui len: con -> cha):
 *
 *   GW (Coordinator)
 *    └─ N  (Router, tang 1)
 *        ├─ N1 (Router, tang 2) ── N1.1 (End Device, tang 3)
 *        └─ N2 (Router, tang 2) ── N2.1 (End Device, tang 3)
 *
 * Nguong canh bao theo vung dat nut (bao cao muc 3.7), chi 2 muc: binh thuong / ALARM.
 * N2, N2.1 chi canh bao nong: nguong duoi 0 = gioi han duoi cua DHT11 nen khong bao gio kich hoat.
 * Doi nguong thi sua ca server/topology.py.
 * period_s: dung chung WSN_PERIOD_S (wsn_topology.h). Doi chu ky thi nap lai ca nut va GW.
 */
static const wsn_node_info_t s_topo[] = {
    /* id          parent        level role                    name    low    high   period_s */
    { WSN_ID_GW,  WSN_ID_NONE,  0,    WSN_ROLE_COORDINATOR,   "GW",   0.0f,  0.0f,  0 },
    { WSN_ID_N,   WSN_ID_GW,    1,    WSN_ROLE_ROUTER,        "N",    18.0f, 40.0f, WSN_PERIOD_S },
    { WSN_ID_N1,  WSN_ID_N,     2,    WSN_ROLE_ROUTER,        "N1",   18.0f, 30.0f, WSN_PERIOD_S },
    { WSN_ID_N2,  WSN_ID_N,     2,    WSN_ROLE_ROUTER,        "N2",    0.0f, 35.0f, WSN_PERIOD_S },
    { WSN_ID_N11, WSN_ID_N1,    3,    WSN_ROLE_END_DEVICE,    "N1.1", 18.0f, 26.0f, WSN_PERIOD_S },
    { WSN_ID_N21, WSN_ID_N2,    3,    WSN_ROLE_END_DEVICE,    "N2.1",  0.0f, 45.0f, WSN_PERIOD_S },
};

#define TOPO_COUNT (sizeof(s_topo) / sizeof(s_topo[0]))
_Static_assert(TOPO_COUNT <= WSN_TOPO_MAX_NODES, "Tang WSN_TOPO_MAX_NODES");

size_t wsn_topo_count(void)
{
    return TOPO_COUNT;
}

const wsn_node_info_t *wsn_topo_at(size_t index)
{
    return (index < TOPO_COUNT) ? &s_topo[index] : NULL;
}

int wsn_topo_index(uint8_t id)
{
    for (size_t i = 0; i < TOPO_COUNT; i++) {
        if (s_topo[i].id == id) {
            return (int)i;
        }
    }
    return -1;
}

const wsn_node_info_t *wsn_topo_get(uint8_t id)
{
    int i = wsn_topo_index(id);
    return (i >= 0) ? &s_topo[i] : NULL;
}

const char *wsn_topo_name(uint8_t id)
{
    const wsn_node_info_t *n = wsn_topo_get(id);
    return n ? n->name : "?";
}

bool wsn_topo_has_children(uint8_t id)
{
    for (size_t i = 0; i < TOPO_COUNT; i++) {
        if (s_topo[i].parent_id == id) {
            return true;
        }
    }
    return false;
}

bool wsn_topo_is_descendant(uint8_t ancestor, uint8_t id)
{
    const wsn_node_info_t *n = wsn_topo_get(id);
    for (int guard = 0; n != NULL && guard < WSN_TOPO_MAX_NODES; guard++) {
        if (n->parent_id == ancestor) {
            return true;
        }
        n = wsn_topo_get(n->parent_id);
    }
    return false;
}

uint8_t wsn_topo_next_hop_down(uint8_t self, uint8_t dst)
{
    const wsn_node_info_t *n = wsn_topo_get(dst);
    for (int guard = 0; n != NULL && guard < WSN_TOPO_MAX_NODES; guard++) {
        if (n->parent_id == self) {
            return n->id;
        }
        n = wsn_topo_get(n->parent_id);
    }
    return WSN_ID_NONE;
}
