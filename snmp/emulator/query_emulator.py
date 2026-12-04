# Stage 1 test: raw SNMP queries against switch_emulator.py, with no bridge or SNMPReader code involved. Just confirms the emulator answers at all.
# Run switch_emulator.py in one terminal (same node!), then this in another: python3 query_emulator.py

import asyncio

from pysnmp.hlapi.v3arch.asyncio import (SnmpEngine, CommunityData, UdpTransportTarget, ContextData, ObjectType, ObjectIdentity, get_cmd,)

HOST = "127.0.0.1"
PORT = 16161 # must match switch_emulator.py's --port

OIDS = {
    "sysUpTime.0": "1.3.6.1.2.1.1.3.0",
    "ifOperStatus.1": "1.3.6.1.2.1.2.2.1.8.1",
    "ifInOctets.1": "1.3.6.1.2.1.2.2.1.10.1",
    "ifOutOctets.1": "1.3.6.1.2.1.2.2.1.16.1",
    "ifHighSpeed.1": "1.3.6.1.2.1.31.1.1.1.15.1",
    "ifOperStatus.99 (NOT emulated - should fail cleanly)": "1.3.6.1.2.1.2.2.1.8.99",
}

async def query_one(engine, name, oid):
    target = await UdpTransportTarget.create((HOST, PORT), timeout = 2, retries = 1)
    error_indication, error_status, _error_index, var_binds = await get_cmd(
        engine,
        CommunityData("public", mpModel = 1),
        target,
        ContextData(),
        ObjectType(ObjectIdentity(oid)),
    )
    if error_indication:
        print(f"{name}: NO RESPONSE ({error_indication}). Is the emulator running on this node?")
        return
    if error_status:
        print(f"{name}: error status = {error_status.prettyPrint()} <- Expected for the .99 case")
        return
    for _oid, val in var_binds:
        print(f"{name}: {val.prettyPrint()}")
        
async def main():
    engine = SnmpEngine()
    print(f"Querying emulator at {HOST}:{PORT} ...\n") 
    for name, oid in OIDS.items():
        await query_one(engine, name, oid)

if __name__ == "__main__": 
    asyncio.run(main())
