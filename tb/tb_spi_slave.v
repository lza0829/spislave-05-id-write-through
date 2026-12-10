`timescale 1ns/1ps

// 片从整包仿真：零档为主，三档抽测写企图；身份/版本禁写须在标志里可核
module tb_spi_slave;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] mode_sel = 0;
    reg cs_n = 1;
    reg sclk = 0;
    reg mosi = 0;
    wire miso;
    wire busy;
    wire [7:0] reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver;

    always #5 clk = ~clk; // 100MHz 系统钟

    spi_slave_top dut (
        .clk(clk), .rst_n(rst_n), .mode_sel(mode_sel),
        .cs_n(cs_n), .sclk(sclk), .mosi(mosi), .miso(miso), .busy(busy),
        .reg_id(reg_id), .reg_status(reg_status), .reg_ctrl(reg_ctrl), .reg_data(reg_data),
        .reg_count(reg_count), .reg_flags(reg_flags), .reg_shadow(reg_shadow), .reg_ver(reg_ver)
    );

    integer cycle;
    integer fail;
    integer i;
    reg [7:0] rx;

    // 写企图记录：供后端核对“多组不同写入值轮换”
    integer att_n;
    reg [7:0] att_val [0:31];
    reg [7:0] flag_before_reset;

    task sys_tick;
        begin
            @(posedge clk);
            #1;
            cycle = cycle + 1;
            $display("ROW %0d mode=%0d cs=%0d sclk=%0d mosi=%0d miso=%0d busy=%0d id=%02h st=%02h ct=%02h da=%02h cn=%02h fl=%02h sh=%02h ve=%02h",
                cycle, mode_sel, cs_n, sclk, mosi, miso, busy,
                reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver);
        end
    endtask

    // 按当前时序档驱动一个比特：先置数据，再走采样边与更新边。
    task spi_bit;
        input bv;
        output mb;
        begin
            mosi = bv;
            repeat (2) sys_tick;
            if (mode_sel[1]) sclk = 0; else sclk = 1; // 第一边沿
            repeat (2) sys_tick;
            if (mode_sel[0] == 1'b0) mb = miso;      // CPHA0 先采样
            if (mode_sel[1]) sclk = 1; else sclk = 0; // 第二边沿
            repeat (2) sys_tick;
            if (mode_sel[0] == 1'b1) mb = miso;      // CPHA1 后采样
        end
    endtask

    task spi_byte;
        input [7:0] din;
        output [7:0] dout;
        integer b;
        reg mb;
        begin
            dout = 8'h00;
            for (b = 7; b >= 0; b = b - 1) begin
                spi_bit(din[b], mb);
                dout = {dout[6:0], mb};
            end
        end
    endtask

    task spi_write8;
        input [6:0] a;
        input [7:0] v;
        reg [7:0] dummy;
        begin
            sclk = mode_sel[1];
            cs_n = 0;
            repeat (3) sys_tick;
            spi_byte({1'b1, a}, dummy);
            spi_byte(v, dummy);
            cs_n = 1;
            sclk = mode_sel[1];
            mosi = 0;
            repeat (4) sys_tick;
        end
    endtask

    task spi_read8;
        input [6:0] a;
        output [7:0] v;
        reg [7:0] dummy;
        begin
            sclk = mode_sel[1];
            cs_n = 0;
            repeat (3) sys_tick;
            spi_byte({1'b0, a}, dummy);
            spi_byte(8'h00, v);
            cs_n = 1;
            sclk = mode_sel[1];
            mosi = 0;
            repeat (4) sys_tick;
        end
    endtask

    // 身份写企图：值写不进、标志须亮，并核对页面侧 reg_id 与接口侧读回一致
    task attempt_id_write;
        input [7:0] val;
        begin
            spi_write8(7'h00, val);
            att_val[att_n] = val;
            att_n = att_n + 1;
            if (reg_id !== 8'hA5) begin
                $display("FAIL id written through val=%02h got=%02h", val, reg_id);
                fail = fail + 1;
            end
            if ((reg_flags & 8'h02) == 0) begin
                $display("FAIL id write flag missing val=%02h fl=%02h", val, reg_flags);
                fail = fail + 1;
            end
            $display("ATTEMPT kind=id mode=%0d val=%02h id=%02h fl=%02h", mode_sel, val, reg_id, reg_flags);
            if (reg_id !== 8'hA5) $display("IDBREAK val=%02h got=%02h mode=%0d", val, reg_id, mode_sel);
            if ((reg_flags & 8'h02) == 0) $display("FLAGMISS val=%02h fl=%02h mode=%0d", val, reg_flags, mode_sel);
            spi_read8(7'h00, rx);
            $display("IDFACE page=%02h iface=%02h mode=%0d", reg_id, rx, mode_sel);
            if (rx !== reg_id) begin
                $display("FAIL id page/iface mismatch page=%02h iface=%02h", reg_id, rx);
                fail = fail + 1;
            end
        end
    endtask

    // 版本写企图：值写不进、标志须亮
    task attempt_ver_write;
        input [7:0] val;
        begin
            spi_write8(7'h07, val);
            att_val[att_n] = val;
            att_n = att_n + 1;
            if (reg_ver !== 8'h31) begin
                $display("FAIL ver written through val=%02h got=%02h", val, reg_ver);
                fail = fail + 1;
            end
            if ((reg_flags & 8'h02) == 0) begin
                $display("FAIL ver write flag missing val=%02h fl=%02h", val, reg_flags);
                fail = fail + 1;
            end
            $display("ATTEMPT kind=ver mode=%0d val=%02h ver=%02h fl=%02h", mode_sel, val, reg_ver, reg_flags);
            if (reg_ver !== 8'h31) $display("VERBREAK val=%02h got=%02h mode=%0d", val, reg_ver, mode_sel);
        end
    endtask

    reg [7:0] id_vals [0:5];
    reg [7:0] ver_vals [0:3];

    initial begin
        cycle = 0;
        fail = 0;
        att_n = 0;
        $display("BEGIN spislave tb");
        mode_sel = 0;
        cs_n = 1;
        sclk = 0;
        mosi = 0;
        rst_n = 0;
        repeat (5) sys_tick;
        rst_n = 1;
        repeat (3) sys_tick;

        id_vals[0] = 8'hFF; id_vals[1] = 8'h00; id_vals[2] = 8'h5A;
        id_vals[3] = 8'hC3; id_vals[4] = 8'h7E; id_vals[5] = 8'h96;
        ver_vals[0] = 8'h99; ver_vals[1] = 8'h00; ver_vals[2] = 8'h31; ver_vals[3] = 8'hC7;

        // ---- 零档为主：读身份 ----
        spi_read8(7'h00, rx);
        if (rx !== 8'hA5) begin $display("FAIL id read got=%02h", rx); fail = fail + 1; end
        if (reg_id !== 8'hA5) begin $display("FAIL reg_id"); fail = fail + 1; end

        // ---- 身份写企图轮换，其间夹合法写数据与读身份 ----
        for (i = 0; i < 6; i = i + 1) begin
            attempt_id_write(id_vals[i]);
            // 紧随的合法写数据不得冲掉标志痕迹
            spi_write8(7'h03, 8'h5C + i);
            if ((reg_flags & 8'h02) == 0) begin
                $display("FAIL flag cleared by legal write i=%0d fl=%02h", i, reg_flags);
                fail = fail + 1;
            end
            if (reg_id !== 8'hA5) begin $display("FAIL id after legal write"); fail = fail + 1; end
            spi_read8(7'h00, rx);
            if (rx !== reg_id) begin $display("FAIL id page/iface mismatch after legal write"); fail = fail + 1; end
        end

        // ---- 版本写企图轮换 ----
        for (i = 0; i < 4; i = i + 1) begin
            attempt_ver_write(ver_vals[i]);
        end
        spi_read8(7'h07, rx);
        if (rx !== 8'h31) begin $display("FAIL ver read got=%02h", rx); fail = fail + 1; end

        // ---- 合法写数据读回 + 影子 ----
        spi_write8(7'h03, 8'h5C);
        if (reg_data !== 8'h5C) begin $display("FAIL data write got=%02h", reg_data); fail = fail + 1; end
        if (reg_shadow !== 8'h5C) begin $display("FAIL shadow"); fail = fail + 1; end
        spi_read8(7'h03, rx);
        if (rx !== 8'h5C) begin $display("FAIL data read got=%02h", rx); fail = fail + 1; end

        // ---- 写控制 ----
        spi_write8(7'h02, 8'h11);
        if (reg_ctrl !== 8'h11) begin $display("FAIL ctrl"); fail = fail + 1; end

        // ---- 计数前进 ----
        if (reg_count < 8'h03) begin $display("FAIL count=%02h", reg_count); fail = fail + 1; end

        // ---- 半截抬片选 ----
        cs_n = 0;
        repeat (2) sys_tick;
        mosi = 1; sclk = 1; repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
        cs_n = 1;
        repeat (4) sys_tick;
        if ((reg_flags & 8'h01) == 0) begin $display("FAIL mid abort flag"); fail = fail + 1; end

        // 记录零档已留下的标志痕迹，稍后核对切档不清
        i = reg_flags;
        if ((reg_flags & 8'h02) == 0) begin $display("FAIL m0 flag lost before switch"); fail = fail + 1; end

        // ---- 三档抽测：切档写企图，邻档不得冲掉零档标志痕迹 ----
        mode_sel = 2'd3;
        sclk = 1;
        repeat (3) sys_tick;
        for (i = 0; i < 3; i = i + 1) begin
            attempt_id_write(id_vals[i]);
            spi_write8(7'h03, 8'hA0 + i);
            if ((reg_flags & 8'h02) == 0) begin
                $display("FAIL m3 flag cleared by legal write i=%0d", i); fail = fail + 1;
            end
        end
        attempt_ver_write(ver_vals[1]);
        spi_read8(7'h00, rx);
        if (rx !== 8'hA5) begin $display("FAIL m3 id read got=%02h", rx); fail = fail + 1; end
        spi_read8(7'h07, rx);
        if (rx !== 8'h31) begin $display("FAIL m3 ver read got=%02h", rx); fail = fail + 1; end

        // 回到零档核对：身份仍在、标志痕迹未被切档写数据冲掉
        mode_sel = 2'd0;
        sclk = 0;
        repeat (3) sys_tick;
        if (dut.u0.regs[0] !== 8'hA5) begin
            $display("FAIL m0 id after mode switch got=%02h", dut.u0.regs[0]); fail = fail + 1;
        end
        if ((dut.u0.regs[5] & 8'h02) == 0) begin
            $display("FAIL m0 flag washed by adjacent mode fl=%02h", dut.u0.regs[5]); fail = fail + 1;
        end

        // ---- 复位清零可写寄存器，身份版本保留 ----
        flag_before_reset = reg_flags;
        if ((flag_before_reset & 8'h02) == 0) begin
            $display("FAIL flag missing just before reset"); fail = fail + 1;
        end
        rst_n = 0;
        repeat (3) sys_tick;
        rst_n = 1;
        repeat (3) sys_tick;
        if (reg_data !== 8'h00 || reg_ctrl !== 8'h00 || reg_count !== 8'h00) begin
            $display("FAIL reset clear"); fail = fail + 1;
        end
        if (reg_id !== 8'hA5 || reg_ver !== 8'h31) begin
            $display("FAIL reset keep id/ver"); fail = fail + 1;
        end

        // ---- 复位后仍可写 ----
        spi_write8(7'h03, 8'hA0);
        if (reg_data !== 8'hA0) begin $display("FAIL post-reset write"); fail = fail + 1; end

        // ---- 连续两笔写 ----
        spi_write8(7'h02, 8'h22);
        spi_write8(7'h03, 8'h33);
        if (reg_ctrl !== 8'h22 || reg_data !== 8'h33) begin
            $display("FAIL multi write"); fail = fail + 1;
        end

        if (busy !== 1'b0) begin $display("FAIL busy stuck"); fail = fail + 1; end

        // 汇总标记：供后端在页/接口同轮核对，而非只看通过横幅
        begin : summary
            integer k, d, distinct, dup;
            reg [7:0] v;
            distinct = 0;
            for (k = 0; k < att_n; k = k + 1) begin
                v = att_val[k];
                dup = 0;
                for (d = 0; d < k; d = d + 1)
                    if (att_val[d] == v) dup = 1;
                if (!dup) distinct = distinct + 1;
            end
            spi_read8(7'h00, rx);
            $display("SUMMARY attempts=%0d distinct=%0d final_id=%02h final_fl=%02h final_ver=%02h",
                att_n, distinct, reg_id, reg_flags, reg_ver);
            $display("IDFINAL page=%02h iface=%02h pre_reset_fl=%02h", reg_id, rx, flag_before_reset);
        end

        if (fail == 0)
            $display("PASS all");
        else
            $display("FAIL count=%0d", fail);
        $finish;
    end
endmodule
