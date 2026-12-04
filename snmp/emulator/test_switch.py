import asyncio

from pysnmp.hlapi.v3arch.asyncio import (
    SnmpEngine,
    CommunityData,
    UdpTransportTarget,
    ContextData,
    ObjectType,
    ObjectIdentity,
    get_cmd,
)

async def main():
    engine = SnmpEngine()

    target = await UdpTransportTarget.create(("127.0.0.1", 1161))

    error_indication, error_status, error_index, var_binds = await get_cmd(
        engine,
        CommunityData("public"),
        target,
        ContextData(),

        # sysName.0
        ObjectType(
            ObjectIdentity("1.3.6.1.2.1.1.5.0")
        ),
    )

    if error_indication:
        print("ERROR:", error_indication)

    elif error_status:
        print(
            "SNMP ERROR:",
            error_status.prettyPrint()
        )

    else:
        for oid, value in var_binds:
            print(
                f"{oid.prettyPrint()} = {value.prettyPrint()}"
            )

    engine.close_dispatcher()

asyncio.run(main())
