// Create functions at code addresses that are only referenced indirectly (task entries, callbacks, pointer tables).
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.symbol.*;
import java.util.*;

public class MoreFuncs extends GhidraScript {
    boolean exec(Address a) { MemoryBlock b = currentProgram.getMemory().getBlock(a); return b != null && b.isExecute(); }
    public void run() throws Exception {
        FunctionManager fm = currentProgram.getFunctionManager();
        Listing L = currentProgram.getListing();
        Set<Address> cand = new TreeSet<>();
        // 1. non-flow references into code that no function starts at (function pointers passed as arguments)
        for (Address src : currentProgram.getReferenceManager().getReferenceSourceIterator(currentProgram.getMinAddress(), true)) {
            for (Reference r : currentProgram.getReferenceManager().getReferencesFrom(src)) {
                Address t = r.getToAddress();
                if (r.getReferenceType().isFlow() || !exec(t)) continue;
                if ((t.getOffset() & 1) != 0) continue;
                Function f = fm.getFunctionContaining(t);
                if (f == null || !f.getEntryPoint().equals(t)) {
                    if (f != null && L.getInstructionAt(t) != null && !r.getReferenceType().isData()) continue;
                    cand.add(t);
                }
            }
        }
        // 2. aligned words in the flash data area that point into code
        Memory m = currentProgram.getMemory();
        Address s = toAddr(0x1004A000), e = toAddr(0x1004F600 - 4);
        for (Address a = s; a.compareTo(e) < 0; a = a.add(4)) {
            long v = m.getInt(a) & 0xffffffffL;
            if ((v & 1) != 0) continue;
            if ((v >= 0x1000A000L && v < 0x1004B000L) || (v >= 0x14400 && v < 0x17E00) || (v >= 0x50000 && v < 0x56400)) {
                Address t = toAddr(v);
                Function f = fm.getFunctionAt(t);
                if (f == null) cand.add(t);
            }
        }
        int made = 0;
        for (Address t : cand) {
            if (fm.getFunctionAt(t) != null) continue;
            Function inside = fm.getFunctionContaining(t);
            if (inside != null) continue;     // a label inside a function: leave it
            if (L.getInstructionAt(t) == null) { if (L.getDefinedDataAt(t) != null) continue; disassemble(t); }
            if (L.getInstructionAt(t) == null) continue;
            if (createFunction(t, null) != null) made++;
        }
        println("MOREFUNCS candidates=" + cand.size() + " created=" + made);
    }
}
