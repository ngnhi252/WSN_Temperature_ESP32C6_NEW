"""Cach ket luan mot node trong mot lan do, theo dung chi tieu trong bao cao.

Dung chung cho wsn_node.py va dashboard de hai noi khong ket luan khac nhau.
"""

# Chi tieu theo so hop (bao cao R5, NFR2, NFR3)
PDR_TARGET = {1: 95.0, 2: 90.0, 3: 90.0}
RTT_TARGET = {1: 300, 2: 500, 3: 600}
MIN_PACKETS = 100   # quy dinh chung cua test plan: >= 100 goi nguon moi cau hinh
MIN_RTT = 100       # muc 3.6: RTT do >= 100 mau


def ket_luan(test, hop, tx, rx, rtt):
    """test: 'T1'..'T8'; tx, rx: so goi phat/nhan; rtt: list RTT hop le (ms), khong gom -1."""
    test = str(test or "").strip().upper()
    if not tx:
        return "KHONG CO DU LIEU"
    if test in ("T4", "T5"):
        return "GHI SO LIEU"            # chi so sanh giua cac kich ban
    if test == "T6":
        return "XEM THOI GIAN"          # thoi gian phat hien < 15 s, thoi gian phuc hoi
    if test not in ("T2", "T3"):
        return "XEM TIEU CHI RIENG"     # T1, T7, T8 khong xet theo PDR/RTT
    if hop not in PDR_TARGET:
        return "THIEU SO HOP"
    if tx < MIN_PACKETS:
        return f"CHUA DU MAU ({tx}/{MIN_PACKETS})"
    if 100.0 * rx / tx < PDR_TARGET[hop]:
        return "KHONG DAT"
    if len(rtt) < MIN_RTT:
        return f"DAT PDR, CHUA DU MAU RTT ({len(rtt)}/{MIN_RTT})"
    return "DAT" if sum(rtt) / len(rtt) <= RTT_TARGET[hop] else "KHONG DAT"
