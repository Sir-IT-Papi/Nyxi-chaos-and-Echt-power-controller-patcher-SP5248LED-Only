import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.*;
public class Stats extends GhidraScript {
    public void run() throws Exception {
        int n=0; long bytes=0;
        for (Function f : currentProgram.getFunctionManager().getFunctions(true)) { n++; bytes += f.getBody().getNumAddresses(); }
        long code=0; for (Instruction i : currentProgram.getListing().getInstructions(true)) code += i.getLength();
        println("STATS functions=" + n + " fnbytes=" + bytes + " codebytes=" + code);
    }
}
