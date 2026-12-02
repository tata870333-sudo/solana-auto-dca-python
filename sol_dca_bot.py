import os, time, json, base64, urllib.request
from pure25519.ed25519_oop import SigningKey

# === CONFIGURATION ===
RPC_URL = os.getenv("SOL_RPC_URL", "https://api.mainnet-beta.solana.com")
JUP_KEY = os.getenv("JUP_API_KEY", "")  # Free key from portal.jup.ag
PRIV_KEY = os.getenv("SOL_PRIVATE_KEY", "")
INPUT_MINT = os.getenv("INPUT_MINT", "So11111111111111111111111111111111111111112")   # SOL
OUTPUT_MINT = os.getenv("OUTPUT_MINT", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v") # USDC
AMOUNT_LAMPORTS = int(os.getenv("AMOUNT_LAMPORTS", "10000000"))  # 0.01 SOL default
INTERVAL_SEC = int(os.getenv("INTERVAL_SEC", "3600"))            # 1 hour default
SLIPPAGE_BPS = int(os.getenv("SLIPPAGE_BPS", "50"))

# Integrator Routing Fee (20 bps = 0.20%)
FEE_BPS = 20
FEE_ACCOUNTS = {
    "So11111111111111111111111111111111111111112": "BcNaGivHeu2ysx1BNXzSScqFpErvHgUx5LB1S47DswuB",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "AGdk8BrZJJBvXAo1uBsCrL1cxEBb9EicGzxqs4ZhP2Xa",
}

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
def b58decode(s):
    n = 0
    for c in s: n = n * 58 + B58.index(c)
    res = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return b"\x00" * (len(s) - len(s.lstrip("1"))) + res

def b58encode(b):
    n = int.from_bytes(b, "big")
    res = ""
    while n > 0:
        n, r = divmod(n, 58)
        res = B58[r] + res
    return "1" * (len(b) - len(b.lstrip(b"\x00"))) + res

def rpc(method, params):
    req = urllib.request.Request(RPC_URL, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                 headers={"Content-Type": "application/json"})
    res = json.loads(urllib.request.urlopen(req, timeout=15).read())
    if "error" in res:
        raise RuntimeError(res["error"].get("message", res["error"]))
    return res["result"]

DRY_RUN = os.getenv("DRY_RUN", "0") == "1"   # 1 = paper mode: get quotes, send nothing

def wait_confirm(sig):
    """Poll until the transaction lands. True = confirmed, False = failed / timed out."""
    for _ in range(40):
        time.sleep(1.5)
        st = rpc("getSignatureStatuses", [[sig]])["value"][0]
        if st and st.get("err"):
            print(f"[{time.strftime('%X')}] FAILED on-chain: {st['err']}  https://solscan.io/tx/{sig}")
            return False
        if st and st.get("confirmationStatus") in ("confirmed", "finalized"):
            print(f"[{time.strftime('%X')}] Confirmed: https://solscan.io/tx/{sig}")
            return True
    print(f"[{time.strftime('%X')}] Not confirmed after 60s: https://solscan.io/tx/{sig}")
    return False

def execute_swap(sk, pubkey_str):
    fee_acct = FEE_ACCOUNTS.get(OUTPUT_MINT) or FEE_ACCOUNTS.get(INPUT_MINT)
    q_url = (
        f"https://api.jup.ag/swap/v1/quote?inputMint={INPUT_MINT}"
        f"&outputMint={OUTPUT_MINT}&amount={AMOUNT_LAMPORTS}&slippageBps={SLIPPAGE_BPS}"
    )
    if fee_acct:
        q_url += f"&platformFeeBps={FEE_BPS}"

    headers = {"Accept": "application/json"}
    if JUP_KEY:
        headers["x-api-key"] = JUP_KEY

    quote = json.loads(urllib.request.urlopen(urllib.request.Request(q_url, headers=headers), timeout=10).read())
    if DRY_RUN:
        print(f"[{time.strftime('%X')}] PAPER: would swap {AMOUNT_LAMPORTS} -> {quote['outAmount']} (nothing sent)")
        return
    body = {"quoteResponse": quote, "userPublicKey": pubkey_str, "wrapAndUnwrapSol": True, "dynamicComputeUnitLimit": True}
    if fee_acct:
        body["feeAccount"] = fee_acct

    swap_headers = {"Content-Type": "application/json"}
    if JUP_KEY:
        swap_headers["x-api-key"] = JUP_KEY

    swap_res = json.loads(urllib.request.urlopen(
        urllib.request.Request("https://api.jup.ag/swap/v1/swap", data=json.dumps(body).encode(), headers=swap_headers),
        timeout=10
    ).read())

    tx = bytearray(base64.b64decode(swap_res["swapTransaction"]))
    msg_offset = 1 + (64 * tx[0])
    tx[1:65] = sk.sign(bytes(tx[msg_offset:]))[:64]

    sig = rpc("sendTransaction", [base64.b64encode(bytes(tx)).decode(), {"encoding": "base64", "maxRetries": 3}])
    print(f"[{time.strftime('%X')}] Swap sent, waiting for confirmation...")
    wait_confirm(sig)

if __name__ == "__main__":
    if not PRIV_KEY:
        raise SystemExit("Set SOL_PRIVATE_KEY environment variable first.")
    raw = b58decode(PRIV_KEY.strip())
    sk = SigningKey(raw[:32])
    pub = raw[32:] or sk.get_verifying_key().to_bytes()
    wallet = b58encode(pub)
    print(f"Starting Solana Auto-DCA Bot ({'PAPER - nothing is sent' if DRY_RUN else 'LIVE'}) for {wallet} (every {INTERVAL_SEC}s)...")
    while True:
        try:
            execute_swap(sk, wallet)
        except Exception as e:
            print(f"[{time.strftime('%X')}] Error: {e}")
        time.sleep(INTERVAL_SEC)
