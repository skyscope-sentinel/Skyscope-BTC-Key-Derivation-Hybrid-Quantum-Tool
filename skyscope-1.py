import os
import time
import json
import base58
import hashlib
import binascii
import multiprocessing as mp
from threading import Thread
from ecdsa import SigningKey, SECP256k1
from qiskit import QuantumCircuit, Aer, execute
from rich.live import Live
from rich.spinner import Spinner
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich.progress import Progress, BarColumn, TextColumn, TimeElapsedColumn, SpinnerColumn

OUTPUT_FILE = os.path.expanduser("~/Desktop/btc-out.txt")
RECEIVER_ADDRESS = "bc1q7exdt2vgrgs6t2v3pzv5hr7hdcwd6mmrxzleq8"
ELECTRUM_HOST = '127.0.0.1'
ELECTRUM_PORT = 7777

def sha256(data): return hashlib.sha256(data).digest()
def ripemd160(data): return hashlib.new('ripemd160', data).digest()

def quantum_random_seed():
    n_qubits = 256
    qc = QuantumCircuit(n_qubits, n_qubits)
    qc.h(range(n_qubits))
    qc.measure(range(n_qubits), range(n_qubits))
    backend = Aer.get_backend('qasm_simulator')
    job = execute(qc, backend=backend, shots=1)
    counts = job.result().get_counts()
    bits_str = list(counts.keys())[0]
    return int(bits_str, 2).to_bytes(32, byteorder='big')

def private_key_to_wif(privkey_bytes):
    extended = b'\x80' + privkey_bytes
    checksum = sha256(sha256(extended))[:4]
    return base58.b58encode(extended + checksum).decode()

def private_key_to_public(privkey_bytes):
    sk = SigningKey.from_string(privkey_bytes, curve=SECP256k1)
    vk = sk.get_verifying_key()
    pubkey = (b'\x02' + vk.to_string()[:32]) if vk.to_string()[-1] % 2 == 0 else (b'\x03' + vk.to_string()[:32])
    return pubkey.hex()

def pubkey_to_address(pubkey_hex):
    pubkey_bytes = bytes.fromhex(pubkey_hex)
    h160 = ripemd160(sha256(pubkey_bytes))
    versioned_payload = b'\x00' + h160
    checksum = sha256(sha256(versioned_payload))[:4]
    return base58.b58encode(versioned_payload+checksum).decode()

def check_balance_electrum(address):
    import socket
    req = json.dumps({"id":1,"method":"blockchain.scripthash.get_balance","params":[address_to_scripthash(address)]}) + "\n"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.connect((ELECTRUM_HOST, ELECTRUM_PORT))
        s.send(req.encode())
        res = s.recv(4096).decode()
        s.close()
        resj = json.loads(res)
        return int(resj.get('result',{}).get('confirmed',0))
    except:
        return 0

def address_to_scripthash(address):
    decoded = base58.b58decode(address)
    h = sha256(decoded)
    return h[::-1].hex()

def worker(task_queue, result_queue, progress_queue):
    while True:
        try:
            _ = task_queue.get(timeout=3)
        except:
            continue
        priv = quantum_random_seed()
        wif = private_key_to_wif(priv)
        pub = private_key_to_public(priv)
        addr = pubkey_to_address(pub)
        balance = check_balance_electrum(addr)
        progress_queue.put(1)
        if balance > 0:
            result_queue.put((wif, addr, balance))

def logger(result_queue, progress_queue):
    import sys
    from rich.console import Console

    console = Console()
    total_checked = 0
    total_found = 0
    latest_found = None

    progress_bar = Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TextColumn("Keys checked: {task.completed}"),
        TextColumn("Positive found: {task.fields[found]}"),
        TimeElapsedColumn(),
    )
    task = progress_bar.add_task("[cyan]Scanning BTC keys...", found=0, total=None)

    with Live(Panel.fit(f"[bold cyan] Skyscope Sentinel Intelligence Hybrid Quantum BTC Derivation Tool\n[italic] Developer Miss Casey Jay Topojani"), refresh_per_second=5):
        with progress_bar:
            while True:
                updated = False
                # Process all currently available messages without blocking
                while not result_queue.empty():
                    wif, addr, bal = result_queue.get()
                    total_found += 1
                    latest_found = (wif, addr, bal)
                    # Save to file
                    with open(OUTPUT_FILE, "a") as f:
                        f.write(f"[Found]\nWIF: {wif}\nAddress: {addr}\nBalance: {bal/1e8:.8f} BTC\n\n")
                    updated = True

                while not progress_queue.empty():
                    _ = progress_queue.get()
                    total_checked += 1
                    updated = True

                if updated:
                    progress_bar.update(task, completed=total_checked, found=total_found)
                    # Optionally print latest found info in console
                    if latest_found:
                        wif, addr, bal = latest_found
                        console.log(f"[bold green]Positive balance found:[/bold green] {bal/1e8:.8f} BTC at {addr}")

                time.sleep(0.1)

def feeder(task_queue):
    while True:
        if task_queue.qsize() < 10000:
            task_queue.put(1)
        else:
            time.sleep(0.01)

if __name__ == "__main__":
    mp.set_start_method('spawn')
    task_queue = mp.Queue(maxsize=10000)
    result_queue = mp.Queue()
    progress_queue = mp.Queue()

    num_cpu = 20
    logger_process = mp.Process(target=logger, args=(result_queue, progress_queue))
    logger_process.daemon = True
    logger_process.start()

    feeder_thread = Thread(target=feeder, args=(task_queue,), daemon=True)
    feeder_thread.start()

    workers = []
    for i in range(num_cpu):
        p = mp.Process(target=worker, args=(task_queue, result_queue, progress_queue))
        p.daemon = True
        p.start()
        workers.append(p)

    try:
        while True:
            time.sleep(5)
    except KeyboardInterrupt:
        print("Exiting gracefully")
