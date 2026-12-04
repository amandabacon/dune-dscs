#from pysnmp.entity import engine, config
#from pysnmp.entity.rfc3413 import cmdrsp, context
#from pysnmp.carrier.asyncio.dgram import udp
#from pysnmp.proto.api import v2c
#
#HOST = "127.0.0.1"
#PORT = 1161
#COMMUNITY = "public" # Read-only; private is for read-write
#
## Create SNMP engine
#snmpEngine = engine.SnmpEngine()
#
## UDP transport
## Port 1161 is used instead of usual port 161.
#config.add_transport(
#    snmpEngine,
#    udp.DOMAIN_NAME,
#    udp.UdpTransport().open_server_mode((HOST, PORT)),
#)
#
## SNMPv2c community-based security scheme of SNMPv1
#config.add_v1_system(
#    snmpEngine,
#    "dune-area",
#    COMMUNITY,
#)
#
## Allow read access to 1.3.6.*
#config.add_vacm_user(
#    snmpEngine,
#    2, # SNMPv2c; can use SNMPv3 which is more secure
#    "dune-area",
#    "noAuthNoPriv", # No credentials
#    (1, 3, 6),
#)
#
## SNMP context / MIB
#snmpContext = context.SnmpContext(snmpEngine)
#
#mibBuilder = snmpContext.get_mib_instrum().get_mib_builder()
#
#MibScalar, MibScalarInstance = mibBuilder.import_symbols(
#    "SNMPv2-SMI",
#    "MibScalar",
#    "MibScalarInstance",
#)
#
## Fake switch sysName
## Standard:
##   sysName.0
##   1.3.6.1.2.1.1.5.0
#sysName = MibScalar(
#    (1, 3, 6, 1, 2, 1, 1, 5),
#    v2c.OctetString(),
#)
#
#sysNameInstance = MibScalarInstance(
#    sysName.name,
#    (0,),
#    v2c.OctetString("dune-switch-01"),
#)
#
#mibBuilder.export_symbols(
#    "__DUNE_SWITCH_EMULATOR",
#    sysName,
#    sysNameInstance,
#)
#
## SNMP command responders
#cmdrsp.GetCommandResponder(snmpEngine, snmpContext)
#cmdrsp.NextCommandResponder(snmpEngine, snmpContext)
#cmdrsp.BulkCommandResponder(snmpEngine, snmpContext)
#
#print("DUNE SNMP switch emulator")
#print("-------------------------")
#print(f"Listening: {HOST}:{PORT}")
#print(f"Community: {COMMUNITY}")
#print("sysName.0: dune-switch-01")
#print()
#print("Ctrl-C to stop")
#
## Keep agent alive
#snmpEngine.transport_dispatcher.job_started(1)
#
#try:
#    snmpEngine.open_dispatcher()
#
#except KeyboardInterrupt:
#    print("\nStopping emulator.")
#
#finally:
#    snmpEngine.close_dispatcher()















# Minimal SNMP agent emulator for a DUNE FD Readout Switch:
# Answers exactly the OIDs marked oid_source: IF-MIB / MIB-II (i.e. real, non-TODO) in devices.yaml - sysUpTime.0, plus per-port ifOperStatus/ifInOctets/ifOutOctets/ifInErrors/ifOutErrors/ifInDiscards/ifOutDiscards/ifHighSpeed for a configurable number of ports.
# It does NOT answer anything for PSU/fan/temperature/identity. Those stay unimplemented here on purpose, exactly as they're unimplemented (TODO) in the devices.yaml, since no vendor MIB exists yet to fake. Don't add those without first deciding what OID they'd really be.
# Counters (ifInOctets/ifOutOctets) increment a random amount every poll so the bridge's derived Rx/TxUtilization calculation has something real to compute against, instead of it always coming back at 0%.

# Usage:
#    python3 switch_emulator.py --ports 3 --port 16161

# Then point a devices.yaml entry at 127.0.0.1:16161 (SNMP's standard port 161 needs root. This defaults to an unprivileged port instead, matching the convention wib/bridge/devices.yaml already uses for its emulator example ports).
# 'SnmpContext' pre-registers a default "" context pointing at a stock MibInstrumController - 'register_context_name()' refuses to overwrite it ("Duplicate contextName"). Replace it directly via 'snmp_context.context_names[b""] = ...' instead (see main() below).
# pysnmp 7.x's agent-instrumentation interface is snake_case ('read_variables'/'read_next_variables'/'write_variables', called with each (name, value) varbind as a separate positional arg). NOT the older camelCase 'readVars'/'readNextVars'/'writeVars' list-based
# interface found in a lot of older pysnmp examples/tutorials online. Using the wrong one doesn't raise an error; pysnmp just silently returns SNMP genErr for every request, which looks identical to a networking problem until check the agent's own interface version.

import argparse
import random
from pysnmp.entity import engine, config
from pysnmp.entity.rfc3413 import cmdrsp, context
from pysnmp.carrier.asyncio.dgram import udp
from pysnmp.proto.api import v2c
from pysnmp.smi import instrum, error as smi_error

# Build in-memory MIB tree answering only the real (non-TODO) OIDs
def build_mib_instrum(num_ports):
    mib_builder = builder.MibBuilder()
    mib_tree = builder.MibScalarInstance # Not used directly; see custom instrum below

    # pysnmp's "MibInstrumController" wants a proper MIB tree to walk. That is heavier machinery than this emulator needs for a fixed, known set of GET-able OIDs. Instead, build a plain dict {oid_tuple: value_fn}
    # and give it a tiny custom MibInstrumController subclass that just looks values up in that dict. Simpler to read, and easy to extend by editing OIDS below rather than wrestling with MIB compilation.
    return SimpleInstrum(num_ports)

# Read-only SNMP GET responder for a fixed OID set. Not a full MIB implementation (no GETNEXT/GETBULK/SET, and no real MIB tree). Only answers exact GETs SNMPReader.read() issues, one OID at a time, matching
# how the real bridge polls. Pretends to be an SNMP agent (this lives on real network hardware and answers queries about it.
class SimpleInstrum(instrum.AbstractMibInstrumController):
    def __init__(self, num_ports):
        self.num_ports = num_ports
        # ifIndex --> running octet counters, so repeated polls show traffic increasing (needed for the bridge's derived-rate math to produce something other than 0%).
        self._rx_octets = {i: random.randint(0, 10000000) for i in range(1, num_ports + 1)}
        self._tx_octets = {i: random.randint(0, 10000000) for i in range(1, num_ports + 1)}
        self._start_centiseconds = random.randint(0, 100000)

    # Build {old_tuple: value} fresh each call; counters advance. Builds fake set of answers each time it's called (fake uptime counter increases). For each fake port, fake "link is up" status, traffic counters that tick upward
    # by a random amount (sims real traffic), error/discard counts frozen at 0 (healthy port), and link speed (1000 Mbps). Rebuilds dict freash every call so repeated polls show counters advancing.
    def _oid_map(self):
        m = {}

        # sysUpTime.0 - MIB-II, centiseconds since boot
        self._start_centiseconds += random.randint(90, 110) # ~1s of real time per poll
        m[(1, 3, 6, 1, 2, 1, 1, 3, 0)] = v2c.TimeTicks(self._start_centiseconds)

        for i in range(1, self.num_ports + 1):
            # ifOperStatus.i - IF-MIB, INTEGER enum: 1 = up, 2 = down, 3 = testing. Emulator always reports "up." Flip this per-port want to test bridge's handling of a down port.
            m[(1, 3, 6, 1, 2, 1, 2, 2, 1, 8, i)] = v2c.Integer(1)

            # Counters advance by a random amount each poll to simulate traffic
            self._rx_octets[i] += random.randint(0, 2000000)
            self._tx_octets[i] += random.randint(0, 2000000)
            m[(1, 3, 6, 1, 2, 1, 2, 2, 1, 10, i)] = v2c.Counter32(self._rx_octets[i] % (2**32))
            m[(1, 3, 6, 1, 2, 1, 2, 2, 1, 16, i)] = v2c.Counter32(self._tx_octets[i] % (2**32))

            # Error/discard counters stay at 0 (a healthy port). Change to nonzero here if want to test alarm/threshold logic.
            m[(1, 3, 6, 1, 2, 1, 2, 2, 1, 14, i)] = v2c.Counter32(0) # ifInErrors
            m[(1, 3, 6, 1, 2, 1, 2, 2, 1, 20, i)] = v2c.Counter32(0) # ifOutErrors
            m[(1, 3, 6, 1, 2, 1, 2, 2, 1, 13, i)] = v2c.Counter32(0) # ifInDiscards
            m[(1, 3, 6, 1, 2, 1, 2, 2, 1, 19, i)] = v2c.Counter32(0) # ifOutDiscards

            # ifHighSpeed.i - IF-MIB, Mbps. Fixed at 1000 (1GbE) for every port; change per-port if want mixed link speeds.
            m[(1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 15, i)] = v2c.Gauge32(1000)

        return m

    # Answer GET request. pysnmp 7.x interface: variadic (name, val) pairs in, a list of (name, val) pairs out; raising one of the  pysnmp.smi.error exceptions is how to report a failure for one
    # OID (idx identifies which varbind in the request failed). Looks up requested OID in that fake answer dict. If found, retuns it. If not, raises an error. Since no PSU/fan/temp/etc OIDs provided, will raise error(s)
    def read_variables(self, *varBinds, **context):
        oid_map = self._oid_map()
        result = []
        for idx, (name, _val) in enumerate(varBinds):
            oid_tuple = tuple(int(x) for x in name)
            if oid_tuple in oid_map:
                result.append((name, oid_map[oid_tuple]))
            else:
                # No such OID emulated - same response a real agent gives for an OID it doesn't implement (e.g. PSU/fan/temperature OIDs, which are intentionally NOT emulated here. See module docstring).
                raise smi_error.NoSuchInstanceError(name = name, idx = idx)
        return result

    # GETNEXT/GETBULK/SET are not implemented. This emulator only needs to answer plain GETs, matching how sensor_readers.py's SNMPReader polls (one get_cmd per OID, never a walk).
    # Broken on purpose. Emulator only answers plain one-at-a-time GETs  not "walk the whole tree" (GETNEXT/GETBULK) or writes (SET).
    def read_next_variables(self, *varBinds, **context):
        for idx, (name, _val) in enumerate(varBinds):
            raise smi_error.EndOfMibViewError(name = name, idx = idx)

    def write_variables(self, *varBinds, **context):
        raise smi_error.NotWritableError(idx = 0)

# Startup part. Opens a UDP socket on chosen port, sets up SNMP's old v1-style community-string auth (public), and plugs. SimpleInstrum in as the thing that answers every request. 
def main():
    parser = argparse.ArgumentParser(description = __doc__)
    parser.add_argument("--host", default = "0.0.0.0", help = "Address to bind (default 0.0.0.0)")
    parser.add_argument("--port", type = int, default = 16161, help = "UDP port (default 16161; 161 needs root)")
    parser.add_argument("--ports", type = int, default = 3, help = "Number of switch ports to emulate (default 3)")
    parser.add_argument("--community", default = "public", help = "SNMP community string (default 'public')")
    args = parser.parse_args()

    snmp_engine = engine.SnmpEngine()

    config.add_transport(
        snmp_engine,
        udp.DOMAIN_NAME,
        udp.UdpTransport().open_server_mode((args.host, args.port)),
    )

    config.add_v1_system(snmp_engine, "emulator-area", args.community)
    config.add_vacm_user(snmp_engine, 2, "emulator-area", "noAuthNoPriv", (1, 3, 6, 1, 2, 1))

    snmp_context = context.SnmpContext(snmp_engine)
    # SnmpContext already registers a default "" context pointing at a stock MibInstrumController. Replace it directly (register_context_name only allows *adding* a new, not-yet-present context name).
    snmp_context.context_names[b""] = SimpleInstrum(args.ports)

    cmdrsp.GetCommandResponder(snmp_engine, snmp_context)
    # GetNextCommandResponder/GetBulkCommandResponder deliberately not registered. See readNextVars note above; a walk against this emulator will time out, only plain gets work.

    print(f"SNMP switch emulator running at udp://{args.host}:{args.port} "
          f"(community = {args.community!r}, ports = 1..{args.ports})")
    print("Answering: sysUpTime.0, ifOperStatus/ifInOctets/ifOutOctets/"
          "ifInErrors/ifOutErrors/ifInDiscards/ifOutDiscards/ifHighSpeed "
          f"for ifIndex 1..{args.ports}")

    snmp_engine.transport_dispatcher.job_started(1)
    try:
        snmp_engine.open_dispatcher()
    except KeyboardInterrupt:
        pass
    finally:
        snmp_engine.close_dispatcher()
        print("Emulator stopped")

if __name__ == "__main__":
    main()
