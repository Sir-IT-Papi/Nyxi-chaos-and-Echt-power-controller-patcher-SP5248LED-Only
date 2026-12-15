// Export every function: decompiled C plus a JSON line of facts (calls, callers, SFRs, RAM globals, strings).
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.address.*;
import ghidra.program.model.symbol.*;
import ghidra.program.model.data.*;
import java.io.*;
import java.util.*;

public class Export2 extends GhidraScript {
    String esc(String s) { return s.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n").replace("\r", "").replace("\t", " "); }
    public void run() throws Exception {
        PrintWriter facts = new PrintWriter(new FileWriter(System.getProperty("user.dir") + "/" + "functions2.jsonl"));
        PrintWriter cout = new PrintWriter(new FileWriter(System.getProperty("user.dir") + "/unused.c"));
        DecompInterface di = new DecompInterface();
        di.openProgram(currentProgram);
        Listing L = currentProgram.getListing();
        ReferenceManager rm = currentProgram.getReferenceManager();
        int n = 0; boolean decompile = false;
        for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
            if (monitor.isCancelled()) break;
            Set<String> calls = new TreeSet<>(), callers = new TreeSet<>(), sfr = new TreeSet<>(), ram = new TreeSet<>(), strs = new TreeSet<>(), data = new TreeSet<>(), hw = new TreeSet<>();
            for (Function c : f.getCalledFunctions(monitor)) calls.add(String.format("%x", c.getEntryPoint().getOffset()));
            for (Function c : f.getCallingFunctions(monitor)) callers.add(String.format("%x", c.getEntryPoint().getOffset()));
            int ninst = 0; Set<String> consts = new TreeSet<>();
            for (Instruction ins : L.getInstructions(f.getBody(), true)) {
                ninst++;
                for (int op = 0; op < ins.getNumOperands(); op++) for (Object o : ins.getOpObjects(op)) if (o instanceof ghidra.program.model.scalar.Scalar) { long v = ((ghidra.program.model.scalar.Scalar) o).getUnsignedValue(); if (v > 8 && v < 0x10000) consts.add(Long.toHexString(v)); }
                for (Reference r : ins.getReferencesFrom()) {
                    if (r.getReferenceType().isFlow()) continue;
                    long t = r.getToAddress().getOffset();
                    String rw = r.getReferenceType().isWrite() ? "w" : "r";
                    if (t < 0x1000) sfr.add(String.format("%x%s", t, rw));
                    else if (t < 0x10000) hw.add(String.format("%x%s", t, rw));
                    else if (t >= 0x10000 && t < 0x20000 && !(t >= 0x14400 && t < 0x17E00)) ram.add(String.format("%x%s", t, rw));
                    else {
                        Data d = L.getDataAt(r.getToAddress());
                        if (d != null && d.hasStringValue()) strs.add(esc(String.valueOf(d.getValue())));
                        else if (t >= 0x10000000) data.add(String.format("%x", t));
                    }
                }
            }
            String c = "";
            if (decompile && f.getBody().getNumAddresses() < 20000) {
                DecompileResults res = di.decompileFunction(f, 60, monitor);
                if (res != null && res.decompileCompleted()) c = res.getDecompiledFunction().getC();
            }
            cout.println("// ===== " + f.getName() + " @ " + f.getEntryPoint());
            cout.println(c);
            facts.println(String.format("{\"addr\":\"%x\",\"name\":\"%s\",\"size\":%d,\"ninst\":%d,\"block\":\"%s\",\"calls\":%s,\"callers\":%s,\"sfr\":%s,\"ram\":%s,\"strings\":%s,\"data\":%s,\"hw\":%s,\"consts\":%s}",
                f.getEntryPoint().getOffset(), esc(f.getName()), f.getBody().getNumAddresses(), ninst,
                currentProgram.getMemory().getBlock(f.getEntryPoint()).getName(),
                js(calls), js(callers), js(sfr), js(ram), js(strs), js(data), js(hw), js(consts)));
            if (++n % 200 == 0) println("exported " + n);
        }
        facts.close(); cout.close();
        println("DONE " + n);
    }
    String js(Set<String> s) {
        StringBuilder b = new StringBuilder("[");
        for (String x : s) { if (b.length() > 1) b.append(","); b.append("\"").append(x).append("\""); }
        return b.append("]").toString();
    }
}
