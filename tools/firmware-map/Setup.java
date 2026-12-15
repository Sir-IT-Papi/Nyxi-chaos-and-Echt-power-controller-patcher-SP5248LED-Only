// Pre-analysis: memory map of the Bluetrum AB532x firmware (flash XIP + code copied to RAM + ROM).
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.symbol.*;
import java.io.*;
import java.nio.file.*;

public class Setup extends GhidraScript {
    Address a(long v) { return currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(v); }
    void init(String name, long at, String file, boolean x) throws Exception {
        byte[] b = Files.readAllBytes(Paths.get(file));
        Memory m = currentProgram.getMemory();
        MemoryBlock blk = m.createInitializedBlock(name, a(at), new ByteArrayInputStream(b), b.length, monitor, false);
        blk.setRead(true); blk.setWrite(true); blk.setExecute(x);
    }
    void uninit(String name, long at, long len, boolean vol) throws Exception {
        MemoryBlock blk = currentProgram.getMemory().createUninitializedBlock(name, a(at), len, false);
        blk.setRead(true); blk.setWrite(true); blk.setVolatile(vol);
    }
    public void run() throws Exception {
        // files are looked up next to this script: app_ram_*.bin, rom.bin (optional), labels.txt
        String dir = getSourceFile().getParentFile().getAbsolutePath() + "/";
        uninit("SFR", 0x0, 0x1000, true);
        uninit("RAM_lo", 0x10000, 0x4400, false);
        init("RAM_code14400", 0x14400, dir + "app_ram_14400.bin", true);
        uninit("RAM_hi", 0x17E00, 0x8200, false);
        init("RAM_code50000", 0x50000, dir + "app_ram_50000.bin", true);
        init("RAM_code54000", 0x54000, dir + "app_ram_54000.bin", true);
        if (new File(dir + "rom.bin").exists()) init("ROM", 0x80000, dir + "rom.bin", true);
        else uninit("ROM", 0x80000, 0x10000, false);
        MemoryBlock flash = currentProgram.getMemory().getBlock(a(0x10000000));
        flash.setName("FLASH_XIP"); flash.setWrite(false); flash.setExecute(true);
        // labels: address name
        for (String line : Files.readAllLines(Paths.get(dir + "labels.txt"))) {
            line = line.trim();
            if (line.isEmpty() || line.startsWith("#")) continue;
            String[] p = line.split("\\s+", 3);
            Address ad = a(Long.parseLong(p[0].replace("0x", ""), 16));
            boolean fn = p.length > 2 && p[2].startsWith("f");
            createLabel(ad, p[1], true, SourceType.USER_DEFINED);
            if (fn) { disassemble(ad); createFunction(ad, p[1]); }
        }
    }
}
