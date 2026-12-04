#!/usr/bin/env python3

import asyncio
from asyncua import Server, ua
from pysnmp.hlapi.v3arch.asyncio import (
    SnmpEngine,
    CommunityData,
    UdpTransportTarget,
    ContextData,
    ObjectType,
    ObjectIdentity,
    get_cmd,
)

# Configuration
SNMP_HOST = "127.0.0.1"
SNMP_PORT = 1161
SNMP_COMMUNITY = "public"

OPCUA_HOST = "127.0.0.1"
OPCUA_PORT = 4840

POLL_INTERVAL = 5

# Standard SNMP sysName.0
OID_SYSNAME = "1.3.6.1.2.1.1.5.0"

# SNMP GET
async def snmp_get(engine, target, oid):
    error_indication, error_status, error_index, var_binds = await get_cmd(
        engine,
        CommunityData(SNMP_COMMUNITY),
        target,
        ContextData(),
        ObjectType(ObjectIdentity(oid)),
    )

    if error_indication:
        raise RuntimeError(f"SNMP communication error: {error_indication}")

    if error_status:
        raise RuntimeError(f"SNMP error: {error_status.prettyPrint()}")

    return var_binds[0][1].prettyPrint()

# Main bridge
async def main():
    # SNMP side
    snmp_engine = SnmpEngine()
    snmp_target = await UdpTransportTarget.create((SNMP_HOST, SNMP_PORT))

    # OPC-UA side
    server = Server()
    await server.init()
    server.set_endpoint(f"opc.tcp://{OPCUA_HOST}:{OPCUA_PORT}/dune/snmp/")
    server.set_server_name("DUNE SNMP to OPC-UA Bridge")

    # Register our own OPC-UA namespace
    namespace_uri = "urn:dune:daq:snmp"
    idx = await server.register_namespace(namespace_uri)

    # OPC-UA object tree
    objects = server.nodes.objects
    daq_switches = await objects.add_object(idx, "DaqSwitches")
    switch = await daq_switches.add_object(idx, "dune-switch-01")
    system = await switch.add_object(idx, "System")

    sysname_node = await system.add_variable(
        idx,
        "Name",
        "",
        varianttype=ua.VariantType.String,
    )

    # Start OPC-UA server
    async with server:

        print()
        print("DUNE SNMP -> OPC-UA bridge")
        print("--------------------------")
        print(
            f"SNMP source: "
            f"{SNMP_HOST}:{SNMP_PORT}"
        )
        print(
            f"OPC-UA: "
            f"opc.tcp://{OPCUA_HOST}:{OPCUA_PORT}/dune/snmp/"
        )
        print(f"Poll rate: {POLL_INTERVAL} s")
        print()
        print("Ctrl-C to stop")
        print()

        try:
            while True:
                try:
                    value = await snmp_get(
                        snmp_engine,
                        snmp_target,
                        OID_SYSNAME,
                    )

                    await sysname_node.write_value(
                        value
                    )

                    print(
                        f"SNMP {OID_SYSNAME}"
                        f" -> OPC-UA Name = {value}"
                    )

                except Exception as exc:
                    print(
                        f"Polling error: {exc}"
                    )

                await asyncio.sleep(POLL_INTERVAL)

        finally:
            snmp_engine.close_dispatcher()


if __name__ == "__main__":
    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print("\nBridge stopped.")
