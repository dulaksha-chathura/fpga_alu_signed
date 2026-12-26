import os

FILES = {
    '.gitignore': r'''quartus/db/
quartus/incremental_db/
quartus/output_files/*
!quartus/output_files/*.sof
!quartus/output_files/*.map.rpt
!quartus/output_files/*.flow.rpt
!quartus/output_files/*.sta.summary
__pycache__/
*.pyc

sim/work/
sim/wave.do
transcript
vsim.wlf
''',

    '.gitattributes': r'''*.sof binary
''',

    'quartus/jtag_alu.qpf': r'''QUARTUS_VERSION = "23.1"
PROJECT_REVISION = "jtag_alu"
''',

    'rtl/jtag_alu.sdc': r'''create_clock -name clk -period 20.000 [get_ports clk]
derive_pll_clocks
derive_clock_uncertainty
create_clock -name altera_reserved_tck -period 100.000 [get_ports altera_reserved_tck]
set_clock_groups -asynchronous -group {clk} -group {altera_reserved_tck}
''',

    'rtl/jtag_alu_top.sv': r'''module jtag_alu_top (
    input wire clk                       // 50 MHz, PIN_R8
);
    wire        tdi, tdo, tck;
    wire [7:0]  ir_in, ir_out;
    wire        cdr, sdr, udr;
    assign ir_out = ir_in;

    sld_virtual_jtag #(
        .sld_auto_instance_index ("NO"),
        .sld_instance_index      (0),
        .sld_ir_width            (8)
    ) u_vjtag (
        .tdi               (tdi),
        .tdo               (tdo),
        .ir_in             (ir_in),
        .ir_out            (ir_out),
        .virtual_state_cdr (cdr),
        .virtual_state_sdr (sdr),
        .virtual_state_udr (udr),
        .tck               (tck)
    );

    wire [63:0] rd_data;
    reg  [63:0] shift_reg = 64'd0;
    reg  [63:0] wr_data_t = 64'd0;
    reg  [6:0]  wr_addr_t = 7'd0;
    reg         wr_tog    = 1'b0;

    always @(posedge tck) begin
        if (cdr)      shift_reg <= rd_data;
        else if (sdr) shift_reg <= {tdi, shift_reg[63:1]};

        if (udr && ir_in[7]) begin
            wr_data_t <= shift_reg;
            wr_addr_t <= ir_in[6:0];
            wr_tog    <= ~wr_tog;
        end
    end
    assign tdo = shift_reg[0];

    reg s1 = 1'b0, s2 = 1'b0, s3 = 1'b0;
    always @(posedge clk) begin
        s1 <= wr_tog;
        s2 <= s1;
        s3 <= s2;
    end
    wire wr_pulse = s2 ^ s3;

    alu_core u_core (
        .clk     (clk),
        .wr_en   (wr_pulse),
        .wr_addr (wr_addr_t),
        .wr_data (wr_data_t),
        .rd_addr (ir_in[6:0]),
        .rd_data (rd_data)
    );
endmodule
''',

    'rtl/alu_core.sv': r'''module alu_core (
    input  wire        clk,
    input  wire        wr_en,
    input  wire [6:0]  wr_addr,
    input  wire [63:0] wr_data,
    input  wire [6:0]  rd_addr,
    output reg  [63:0] rd_data
);
    localparam [63:0] ID = 64'hC0DEA1B200000002;

    reg [31:0]  ctrl = 32'd0;
    reg [127:0] opa  = 128'd0, opb = 128'd0;
    reg [255:0] result = 256'd0;
    reg         busy = 1'b0, done_lvl = 1'b0, div0_r = 1'b0;
    reg [31:0]  cycles = 32'd0;
    reg         start_p = 1'b0, soft_rst = 1'b0;

    wire [1:0] op   = ctrl[1:0];
    wire [2:0] wsel = ctrl[4:2];
    wire [2:0] ssel = ctrl[7:5];
    wire [2:0] nsz  = (ssel == 3'd0) ? 3'd3 : (ssel == 3'd1) ? 3'd5 : 3'd7;

    wire wr_a = wr_en && (wr_addr[6:4] == 3'd2) && (wr_addr[3:0] < 4'd7);
    wire wr_b = wr_en && (wr_addr[6:4] == 3'd3) && (wr_addr[3:0] < 4'd7);

    always @(posedge clk) begin
        start_p  <= 1'b0;
        soft_rst <= 1'b0;
        if (wr_en) begin
            case (wr_addr)
                7'h01: begin
                    ctrl <= wr_data[31:0];
                    if (wr_data[31])                   soft_rst <= 1'b1;
                    else if (wr_data[16] && !busy)     start_p  <= 1'b1;
                end
                7'h10: opa[63:0]    <= wr_data;
                7'h11: opa[127:64]  <= wr_data;
                7'h12: opb[63:0]    <= wr_data;
                7'h13: opb[127:64]  <= wr_data;
                default: ;
            endcase
        end
    end

    wire st_mul = start_p && (op == 2'd0);
    wire st_div = start_p && (op == 2'd1);
    wire st_mm  = start_p && (op == 2'd2);

    wire [255:0] mul_p;
    wire         d_mul;
    mul_unit u_mul (
        .clk(clk), .rst(soft_rst), .start(st_mul), .wsel(wsel),
        .a(opa), .b(opb), .p(mul_p), .done(d_mul)
    );

    wire [127:0] div_q, div_r;
    wire         d_div, z_div;
    div_unit u_div (
        .clk(clk), .rst(soft_rst), .start(st_div), .wsel(wsel),
        .a(opa), .b(opb), .q(div_q), .r(div_r), .done(d_div), .div0(z_div)
    );

    wire        d_mm;
    wire [63:0] mm_rd;
    mm_unit u_mm (
        .clk(clk), .rst(soft_rst), .start(st_mm), .n(nsz),
        .wr_a(wr_a), .wr_b(wr_b), .wr_word(wr_addr[2:0]), .wr_data(wr_data),
        .rd_word(rd_addr[4:0]), .rd_data(mm_rd), .done(d_mm)
    );

    wire unit_done = d_mul | d_div | d_mm;

    always @(posedge clk) begin
        if (soft_rst) begin
            busy <= 1'b0; done_lvl <= 1'b0;
        end else if (start_p) begin
            busy <= 1'b1; done_lvl <= 1'b0; cycles <= 32'd1; div0_r <= 1'b0;
        end else if (busy) begin
            cycles <= cycles + 32'd1;
            if (unit_done) begin
                busy <= 1'b0; done_lvl <= 1'b1;
                if (op == 2'd0) result <= mul_p;
                if (op == 2'd1) begin result <= {div_r, div_q}; div0_r <= z_div; end
            end
        end
    end

    always @* begin
        rd_data = 64'd0;
        case (rd_addr)
            7'h00: rd_data = ID;
            7'h01: rd_data = {32'd0, ctrl};
            7'h02: rd_data = {61'd0, div0_r, done_lvl, busy};
            7'h03: rd_data = {32'd0, cycles};
            7'h10: rd_data = opa[63:0];
            7'h11: rd_data = opa[127:64];
            7'h12: rd_data = opb[63:0];
            7'h13: rd_data = opb[127:64];
            7'h14: rd_data = result[63:0];
            7'h15: rd_data = result[127:64];
            7'h16: rd_data = result[191:128];
            7'h17: rd_data = result[255:192];
            default: if (rd_addr[6:5] == 2'b10) rd_data = mm_rd;
        endcase
    end
endmodule
''',

    'rtl/mul_shiftadd.sv': r'''module mul_unit (
    input  wire         clk, rst, start,
    input  wire [2:0]   wsel,
    input  wire [127:0] a, b,
    output wire [255:0] p,
    output reg          done
);
    wire [8:0]   n    = 9'd8 << wsel;
    wire [127:0] mask = (128'd1 << n) - 128'd1;
    wire [127:0] ax   = a[n - 9'd1] ? (a | ~mask) : (a & mask);   // sign-extended operand

    reg [127:0] ar, mb, acc;
    reg [8:0]   cnt;
    reg         busy = 1'b0;
    wire         last = (cnt == n - 9'd1);                        // multiplier sign bit
    wire [128:0] accx = {acc[127], acc};
    wire [128:0] arx  = {ar[127], ar};
    wire [128:0] sum  = !mb[0] ? accx : last ? (accx - arx) : (accx + arx);

    always @(posedge clk) begin
        done <= 1'b0;
        if (rst) busy <= 1'b0;
        else if (start && !busy) begin
            ar <= ax; mb <= b & mask; acc <= 128'd0; cnt <= 9'd0; busy <= 1'b1;
        end else if (busy) begin
            acc <= sum[128:1];
            mb  <= {sum[0], mb[127:1]};
            cnt <= cnt + 9'd1;
            if (cnt == n - 9'd1) begin busy <= 1'b0; done <= 1'b1; end
        end
    end

    wire [255:0] raw = {acc, mb};
    assign p = (wsel == 3'd0) ? {{120{raw[255]}}, raw[255:120]} :
               (wsel == 3'd1) ? {{112{raw[255]}}, raw[255:112]} :
               (wsel == 3'd2) ? {{96{raw[255]}},  raw[255:96]}  :
               (wsel == 3'd3) ? {{64{raw[255]}},  raw[255:64]}  : raw;
endmodule
''',

    'rtl/mul_booth4.sv': r'''module mul_unit (
    input  wire         clk, rst, start,
    input  wire [2:0]   wsel,
    input  wire [127:0] a, b,
    output wire [255:0] p,
    output reg          done
);
    wire [8:0]   n    = 9'd8 << wsel;
    wire [127:0] mask = (128'd1 << n) - 128'd1;
    wire [127:0] ax   = a[n - 9'd1] ? (a | ~mask) : (a & mask);   // sign-extended operand

    reg  [127:0] ar, mb;
    reg  signed [130:0] acc;
    reg          mq;
    reg  [8:0]   cnt;
    reg          busy = 1'b0;

    wire last = (cnt == (n >> 1) - 9'd1);
    wire [2:0] bits = {mb[1], mb[0], mq};
    wire signed [130:0] aa = {{3{ar[127]}}, ar};
    reg  signed [130:0] pp;
    always @* begin
        case (bits)
            3'b001, 3'b010: pp = aa;
            3'b011:         pp = aa <<< 1;
            3'b100:         pp = -(aa <<< 1);
            3'b101, 3'b110: pp = -aa;
            default:        pp = 131'sd0;
        endcase
    end
    wire signed [130:0] nacc = acc + pp;

    always @(posedge clk) begin
        done <= 1'b0;
        if (rst) busy <= 1'b0;
        else if (start && !busy) begin
            ar <= ax; mb <= b & mask; acc <= 131'sd0; mq <= 1'b0; cnt <= 9'd0; busy <= 1'b1;
        end else if (busy) begin
            cnt <= cnt + 9'd1;
            acc <= nacc >>> 2;
            mb  <= {nacc[1:0], mb[127:2]};
            mq  <= mb[1];
            if (last) begin busy <= 1'b0; done <= 1'b1; end
        end
    end

    wire [255:0] raw = {acc[127:0], mb};
    assign p = (wsel == 3'd0) ? {{120{raw[255]}}, raw[255:120]} :
               (wsel == 3'd1) ? {{112{raw[255]}}, raw[255:112]} :
               (wsel == 3'd2) ? {{96{raw[255]}},  raw[255:96]}  :
               (wsel == 3'd3) ? {{64{raw[255]}},  raw[255:64]}  : raw;
endmodule
''',

    'rtl/mul_csa16.sv': r'''module csa144 (input wire [143:0] x, y, z, output wire [143:0] s, c);
    assign s = x ^ y ^ z;
    assign c = ((x & y) | (x & z) | (y & z)) << 1;
endmodule

module mul_unit (
    input  wire         clk, rst, start,
    input  wire [2:0]   wsel,
    input  wire [127:0] a, b,
    output wire [255:0] p,
    output reg          done
);
    wire [8:0]   n    = 9'd8 << wsel;
    wire [127:0] mask = (128'd1 << n) - 128'd1;
    wire [127:0] ax   = a[n - 9'd1] ? (a | ~mask) : (a & mask);   // sign-extended operands
    wire [127:0] bx   = b[n - 9'd1] ? (b | ~mask) : (b & mask);
    wire [3:0]   m    = (wsel <= 3'd1) ? 4'd1 : (wsel == 3'd2) ? 4'd2 : (wsel == 3'd3) ? 4'd4 : 4'd8;

    reg [127:0] ar, mb, acc;
    reg [3:0]   cnt;
    reg         busy = 1'b0;

    wire [143:0] t0 [0:16];
    wire [143:0] arx = {{16{ar[127]}}, ar};
    wire         neg = (cnt == m - 4'd1) & mb[15];   // multiplier sign bit: weight -2^15
    genvar i;
    generate
        for (i = 0; i < 15; i = i + 1) begin : g_pp
            assign t0[i] = (arx & {144{mb[i]}}) << i;
        end
    endgenerate
    assign t0[15] = ((arx & {144{mb[15]}}) << 15) ^ {144{neg}};   // one's complement; +1 below
    assign t0[16] = {{16{acc[127]}}, acc};

    wire [143:0] t1 [0:11], t2 [0:7], t3 [0:5], t4 [0:3], t5 [0:2], t6 [0:1];
    generate
        for (i = 0; i < 5; i = i + 1) begin : g1
            csa144 u(t0[3*i], t0[3*i+1], t0[3*i+2], t1[2*i], t1[2*i+1]);
        end
        for (i = 0; i < 4; i = i + 1) begin : g2
            csa144 u(t1[3*i], t1[3*i+1], t1[3*i+2], t2[2*i], t2[2*i+1]);
        end
        for (i = 0; i < 2; i = i + 1) begin : g3
            csa144 u(t2[3*i], t2[3*i+1], t2[3*i+2], t3[2*i], t3[2*i+1]);
        end
        for (i = 0; i < 2; i = i + 1) begin : g4
            csa144 u(t3[3*i], t3[3*i+1], t3[3*i+2], t4[2*i], t4[2*i+1]);
        end
    endgenerate

    assign t1[10] = t0[15];
    assign t1[11] = t0[16];
    assign t3[4]  = t2[6];
    assign t3[5]  = t2[7];
    csa144 u5 (t4[0], t4[1], t4[2], t5[0], t5[1]);
    assign t5[2] = t4[3];
    csa144 u6 (t5[0], t5[1], t5[2], t6[0], t6[1]);
    // t6[1] is a carry vector, so its bit 0 is free for the two's-complement +1
    wire [143:0] sum = t6[0] + {t6[1][143:1], neg};

    always @(posedge clk) begin
        done <= 1'b0;
        if (rst) busy <= 1'b0;
        else if (start && !busy) begin
            ar <= ax; mb <= bx; acc <= 128'd0; cnt <= 4'd0; busy <= 1'b1;
        end else if (busy) begin
            acc <= sum[143:16];
            mb  <= {sum[15:0], mb[127:16]};
            cnt <= cnt + 4'd1;
            if (cnt == m - 4'd1) begin busy <= 1'b0; done <= 1'b1; end
        end
    end

    wire [255:0] raw = {acc, mb};
    assign p = (wsel == 3'd0) ? {{120{raw[255]}}, raw[255:120]} :
               (wsel == 3'd1) ? {{112{raw[255]}}, raw[255:112]} :
               (wsel == 3'd2) ? {{96{raw[255]}},  raw[255:96]}  :
               (wsel == 3'd3) ? {{64{raw[255]}},  raw[255:64]}  : raw;
endmodule
''',

    'rtl/mul_stub.sv': r'''module mul_unit (
    input  wire         clk, rst, start,
    input  wire [2:0]   wsel,
    input  wire [127:0] a, b,
    output wire [255:0] p,
    output wire         done
);
    assign p = 256'd0;
    assign done = 1'b0;
endmodule
''',

    'rtl/div_restoring.sv': r'''module div_unit (
    input  wire         clk, rst, start,
    input  wire [2:0]   wsel,
    input  wire [127:0] a, b,
    output wire [127:0] q, r,
    output reg          done,
    output reg          div0
);
    wire [8:0]   n    = 9'd8 << wsel;
    wire [127:0] mask = (128'd1 << n) - 128'd1;
    wire         sa   = a[n - 9'd1];
    wire         sb   = b[n - 9'd1];
    wire [127:0] am   = (sa ? (~a + 128'd1) : a) & mask;   // magnitudes
    wire [127:0] bm   = (sb ? (~b + 128'd1) : b) & mask;
    wire [127:0] aal  = (wsel == 3'd0) ? (am << 120) :
                        (wsel == 3'd1) ? (am << 112) :
                        (wsel == 3'd2) ? (am << 96)  :
                        (wsel == 3'd3) ? (am << 64)  : am;

    reg [127:0] rem, quo, dv;
    reg [8:0]   cnt;
    reg         neg_q = 1'b0, neg_r = 1'b0;
    reg         busy = 1'b0;

    wire [128:0] sh   = {rem, quo[127]};
    wire [129:0] diff = {1'b0, sh} - {2'b00, dv};

    always @(posedge clk) begin
        done <= 1'b0;
        if (rst) busy <= 1'b0;
        else if (start && !busy) begin
            rem <= 128'd0; quo <= aal; dv <= bm; cnt <= 9'd0; busy <= 1'b1; div0 <= (bm == 128'd0);
            neg_q <= sa ^ sb; neg_r <= sa;
        end else if (busy) begin
            if (diff[129]) begin
                rem <= sh[127:0];
                quo <= {quo[126:0], 1'b0};
            end else begin
                rem <= diff[127:0];
                quo <= {quo[126:0], 1'b1};
            end
            cnt <= cnt + 9'd1;
            if (cnt == n - 9'd1) begin busy <= 1'b0; done <= 1'b1; end
        end
    end

    // Quotient truncates towards zero; remainder takes the sign of the dividend.
    wire [127:0] qs = neg_q ? (~quo + 128'd1) : quo;
    wire [127:0] rs = neg_r ? (~rem + 128'd1) : rem;
    assign q = qs[n - 9'd1] ? (qs | ~mask) : (qs & mask);   // sign-extend from n bits
    assign r = rs[n - 9'd1] ? (rs | ~mask) : (rs & mask);
endmodule
''',

    'rtl/div_nonrest.sv': r'''module div_unit (
    input  wire         clk, rst, start,
    input  wire [2:0]   wsel,
    input  wire [127:0] a, b,
    output wire [127:0] q, r,
    output reg          done,
    output reg          div0
);
    wire [8:0]   n    = 9'd8 << wsel;
    wire [127:0] mask = (128'd1 << n) - 128'd1;
    wire         sa   = a[n - 9'd1];
    wire         sb   = b[n - 9'd1];
    wire [127:0] am   = (sa ? (~a + 128'd1) : a) & mask;   // magnitudes
    wire [127:0] bm   = (sb ? (~b + 128'd1) : b) & mask;
    wire [127:0] aal  = (wsel == 3'd0) ? (am << 120) :
                        (wsel == 3'd1) ? (am << 112) :
                        (wsel == 3'd2) ? (am << 96)  :
                        (wsel == 3'd3) ? (am << 64)  : am;

    reg [129:0] rem;
    reg [127:0] quo, dv;
    reg [8:0]   cnt;
    reg         neg_q = 1'b0, neg_r = 1'b0;
    reg         busy = 1'b0, fix = 1'b0;

    wire [129:0] sh = {rem[128:0], quo[127]};
    wire [129:0] nr = rem[129] ? (sh + {2'b00, dv}) : (sh - {2'b00, dv});

    always @(posedge clk) begin
        done <= 1'b0;
        if (rst) begin busy <= 1'b0; fix <= 1'b0; end
        else if (start && !busy) begin
            rem <= 130'd0; quo <= aal; dv <= bm; cnt <= 9'd0; busy <= 1'b1; fix <= 1'b0;
            div0 <= (bm == 128'd0);
            neg_q <= sa ^ sb; neg_r <= sa;
        end else if (busy) begin
            if (!fix) begin
                rem <= nr;
                quo <= {quo[126:0], ~nr[129]};
                cnt <= cnt + 9'd1;
                if (cnt == n - 9'd1) fix <= 1'b1;
            end else begin
                if (rem[129]) rem <= rem + {2'b00, dv};
                fix <= 1'b0; busy <= 1'b0; done <= 1'b1;
            end
        end
    end

    // Quotient truncates towards zero; remainder takes the sign of the dividend.
    wire [127:0] qs = neg_q ? (~quo + 128'd1) : quo;
    wire [127:0] rs = neg_r ? (~rem[127:0] + 128'd1) : rem[127:0];
    assign q = qs[n - 9'd1] ? (qs | ~mask) : (qs & mask);   // sign-extend from n bits
    assign r = rs[n - 9'd1] ? (rs | ~mask) : (rs & mask);
endmodule
''',

    'rtl/div_radix4.sv': r'''module div_unit (
    input  wire         clk, rst, start,
    input  wire [2:0]   wsel,
    input  wire [127:0] a, b,
    output wire [127:0] q, r,
    output reg          done,
    output reg          div0
);
    wire [8:0]   n    = 9'd8 << wsel;
    wire [127:0] mask = (128'd1 << n) - 128'd1;
    wire         sa   = a[n - 9'd1];
    wire         sb   = b[n - 9'd1];
    wire [127:0] am   = (sa ? (~a + 128'd1) : a) & mask;   // magnitudes
    wire [127:0] bm   = (sb ? (~b + 128'd1) : b) & mask;
    wire [127:0] aal  = (wsel == 3'd0) ? (am << 120) :
                        (wsel == 3'd1) ? (am << 112) :
                        (wsel == 3'd2) ? (am << 96)  :
                        (wsel == 3'd3) ? (am << 64)  : am;

    reg [127:0] rem, quo, dv;
    reg [8:0]   cnt;
    reg         neg_q = 1'b0, neg_r = 1'b0;
    reg         busy = 1'b0;

    wire [128:0] sh1 = {rem, quo[127]};
    wire [129:0] d1  = {1'b0, sh1} - {2'b00, dv};
    wire         q1  = ~d1[129];
    wire [127:0] r1  = q1 ? d1[127:0] : sh1[127:0];

    wire [128:0] sh2 = {r1, quo[126]};
    wire [129:0] d2  = {1'b0, sh2} - {2'b00, dv};
    wire         q2  = ~d2[129];
    wire [127:0] r2  = q2 ? d2[127:0] : sh2[127:0];

    always @(posedge clk) begin
        done <= 1'b0;
        if (rst) busy <= 1'b0;
        else if (start && !busy) begin
            rem <= 128'd0; quo <= aal; dv <= bm; cnt <= 9'd0; busy <= 1'b1; div0 <= (bm == 128'd0);
            neg_q <= sa ^ sb; neg_r <= sa;
        end else if (busy) begin
            rem <= r2;
            quo <= {quo[125:0], q1, q2};
            cnt <= cnt + 9'd1;
            if (cnt == (n >> 1) - 9'd1) begin busy <= 1'b0; done <= 1'b1; end
        end
    end

    // Quotient truncates towards zero; remainder takes the sign of the dividend.
    wire [127:0] qs = neg_q ? (~quo + 128'd1) : quo;
    wire [127:0] rs = neg_r ? (~rem + 128'd1) : rem;
    assign q = qs[n - 9'd1] ? (qs | ~mask) : (qs & mask);   // sign-extend from n bits
    assign r = rs[n - 9'd1] ? (rs | ~mask) : (rs & mask);
endmodule
''',

    'rtl/div_stub.sv': r'''module div_unit (
    input  wire         clk, rst, start,
    input  wire [2:0]   wsel,
    input  wire [127:0] a, b,
    output wire [127:0] q, r,
    output wire         done, div0
);
    assign q = 128'd0;
    assign r = 128'd0;
    assign done = 1'b0;
    assign div0 = 1'b0;
endmodule
''',

    'rtl/smul8.sv': r'''// Signed 8x8 array multiplier. Row 7 has weight -2^7, so it is subtracted
// (inverted, plus a carry-in of 1).
module smul8 (input wire [7:0] a, b, output wire [15:0] p);
    wire [15:0] ax = {{8{a[7]}}, a};
    wire [15:0] pp [0:7];
    genvar i;
    generate
        for (i = 0; i < 7; i = i + 1) begin : g
            assign pp[i] = (ax & {16{b[i]}}) << i;
        end
    endgenerate
    assign pp[7] = ((ax & {16{b[7]}}) << 7) ^ {16{b[7]}};
    assign p = ((pp[0] + pp[1]) + (pp[2] + pp[3])) + ((pp[4] + pp[5]) + (pp[6] + pp[7]))
             + {15'd0, b[7]};
endmodule
''',

    'rtl/mm_rowpar.sv': r'''module mm_unit (
    input  wire        clk, rst, start,
    input  wire [2:0]  n,
    input  wire        wr_a, wr_b,
    input  wire [2:0]  wr_word,
    input  wire [63:0] wr_data,
    input  wire [4:0]  rd_word,
    output reg  [63:0] rd_data,
    output reg         done
);
    (* ramstyle = "logic" *) reg [7:0]  am [0:48];
    (* ramstyle = "logic" *) reg [7:0]  bm [0:48];
    (* ramstyle = "logic" *) reg [31:0] cm [0:48];

    integer e, k, j;
    reg [6:0] widx;
    always @(posedge clk) begin
        for (e = 0; e < 8; e = e + 1) begin
            widx = {wr_word, 3'b000} + e;
            if (widx < 7'd49) begin
                if (wr_a) am[widx] <= wr_data[8*e +: 8];
                if (wr_b) bm[widx] <= wr_data[8*e +: 8];
            end
        end
    end

    reg [6:0] lo_i, hi_i;
    always @* begin
        lo_i = {rd_word, 1'b0};
        hi_i = {rd_word, 1'b1};
        rd_data = 64'd0;
        if (rd_word <= 5'd24)
            rd_data = {(hi_i < 7'd49) ? cm[hi_i] : 32'd0, cm[lo_i]};
    end

    reg [7:0] arow [0:6];
    wire [31:0] rowsum [0:6];
    genvar gj;
    generate
        for (gj = 0; gj < 7; gj = gj + 1) begin : g_col
            wire [15:0] p0, p1, p2, p3, p4, p5, p6;
            smul8 u0 (arow[0], bm[0  + gj], p0);
            smul8 u1 (arow[1], bm[7  + gj], p1);
            smul8 u2 (arow[2], bm[14 + gj], p2);
            smul8 u3 (arow[3], bm[21 + gj], p3);
            smul8 u4 (arow[4], bm[28 + gj], p4);
            smul8 u5 (arow[5], bm[35 + gj], p5);
            smul8 u6 (arow[6], bm[42 + gj], p6);
            assign rowsum[gj] = {{16{p0[15]}}, p0} +
                                "{{16{p1[15]}}, p1} +
                                "{{16{p2[15]}}, p2} +
                                "{{16{p3[15]}}, p3} +
                                "{{16{p4[15]}}, p4} +
                                "{{16{p5[15]}}, p5} +
                                "{{16{p6[15]}}, p6};
        end
    endgenerate

    reg        busy = 1'b0, issuing = 1'b0, v1 = 1'b0;
    reg [2:0]  row, row_d;
    wire [2:0] nm1 = n - 3'd1;
    wire [5:0] row_base = {row, 3'b000} - row;
    wire [5:0] out_base = {row_d, 3'b000} - row_d;

    always @(posedge clk) begin
        done <= 1'b0;
        v1   <= 1'b0;
        if (rst) begin
            busy <= 1'b0; issuing <= 1'b0;
        end else if (start && !busy) begin
            busy <= 1'b1; issuing <= 1'b1; row <= 3'd0;
        end else if (busy) begin
            if (issuing) begin
                for (k = 0; k < 7; k = k + 1) arow[k] <= am[row_base + k];
                v1 <= 1'b1; row_d <= row;
                if (row == nm1) issuing <= 1'b0; else row <= row + 3'd1;
            end
            if (v1) begin
                for (j = 0; j < 7; j = j + 1) cm[out_base + j] <= rowsum[j];
                if (row_d == nm1) begin busy <= 1'b0; done <= 1'b1; end
            end
        end
    end
endmodule
''',

    'rtl/mm_serial.sv': r'''module mm_unit (
    input  wire        clk, rst, start,
    input  wire [2:0]  n,
    input  wire        wr_a, wr_b,
    input  wire [2:0]  wr_word,
    input  wire [63:0] wr_data,
    input  wire [4:0]  rd_word,
    output reg  [63:0] rd_data,
    output reg         done
);
    (* ramstyle = "logic" *) reg [7:0]  am [0:48];
    (* ramstyle = "logic" *) reg [7:0]  bm [0:48];
    (* ramstyle = "logic" *) reg [31:0] cm [0:48];

    integer e;
    reg [6:0] widx;
    always @(posedge clk) begin
        for (e = 0; e < 8; e = e + 1) begin
            widx = {wr_word, 3'b000} + e;
            if (widx < 7'd49) begin
                if (wr_a) am[widx] <= wr_data[8*e +: 8];
                if (wr_b) bm[widx] <= wr_data[8*e +: 8];
            end
        end
    end

    reg [6:0] lo_i, hi_i;
    always @* begin
        lo_i = {rd_word, 1'b0};
        hi_i = {rd_word, 1'b1};
        rd_data = 64'd0;
        if (rd_word <= 5'd24)
            rd_data = {(hi_i < 7'd49) ? cm[hi_i] : 32'd0, cm[lo_i]};
    end

    reg  [2:0]  ii, jj, kk;
    reg  [31:0] macc;
    reg         busy = 1'b0;
    wire [2:0]  nm1     = n - 3'd1;
    wire [5:0]  a_idx   = {ii, 3'b000} - ii + kk;
    wire [5:0]  b_idx   = {kk, 3'b000} - kk + jj;
    wire [5:0]  ser_out = {ii, 3'b000} - ii + jj;
    wire [15:0] mac_p;
    smul8 u_mac (am[a_idx], bm[b_idx], mac_p);
    wire [31:0] mac_sum = ((kk == 3'd0) ? 32'd0 : macc) + {{16{mac_p[15]}}, mac_p};

    always @(posedge clk) begin
        done <= 1'b0;
        if (rst) busy <= 1'b0;
        else if (start && !busy) begin
            busy <= 1'b1; ii <= 3'd0; jj <= 3'd0; kk <= 3'd0;
        end else if (busy) begin
            macc <= mac_sum;
            if (kk == nm1) begin
                cm[ser_out] <= mac_sum;
                kk <= 3'd0;
                if (jj == nm1) begin
                    jj <= 3'd0;
                    if (ii == nm1) begin busy <= 1'b0; done <= 1'b1; end
                    else ii <= ii + 3'd1;
                end else jj <= jj + 3'd1;
            end else kk <= kk + 3'd1;
        end
    end
endmodule
''',

    'rtl/mm_vector.sv': r'''module mm_unit (
    input  wire        clk, rst, start,
    input  wire [2:0]  n,
    input  wire        wr_a, wr_b,
    input  wire [2:0]  wr_word,
    input  wire [63:0] wr_data,
    input  wire [4:0]  rd_word,
    output reg  [63:0] rd_data,
    output reg         done
);
    (* ramstyle = "logic" *) reg [7:0]  am [0:48];
    (* ramstyle = "logic" *) reg [7:0]  bm [0:48];
    (* ramstyle = "logic" *) reg [31:0] cm [0:48];

    integer e, k;
    reg [6:0] widx;
    always @(posedge clk) begin
        for (e = 0; e < 8; e = e + 1) begin
            widx = {wr_word, 3'b000} + e;
            if (widx < 7'd49) begin
                if (wr_a) am[widx] <= wr_data[8*e +: 8];
                if (wr_b) bm[widx] <= wr_data[8*e +: 8];
            end
        end
    end

    reg [6:0] lo_i, hi_i;
    always @* begin
        lo_i = {rd_word, 1'b0};
        hi_i = {rd_word, 1'b1};
        rd_data = 64'd0;
        if (rd_word <= 5'd24)
            rd_data = {(hi_i < 7'd49) ? cm[hi_i] : 32'd0, cm[lo_i]};
    end

    reg  [7:0]  va [0:6], vb [0:6];
    wire [15:0] vp [0:6];
    genvar gv;
    generate
        for (gv = 0; gv < 7; gv = gv + 1) begin : g_vec
            smul8 u (va[gv], vb[gv], vp[gv]);
        end
    endgenerate
    wire [31:0] vsum = {{16{vp[0][15]}}, vp[0]} +
                       {{16{vp[1][15]}}, vp[1]} +
                       {{16{vp[2][15]}}, vp[2]} +
                       {{16{vp[3][15]}}, vp[3]} +
                       {{16{vp[4][15]}}, vp[4]} +
                       {{16{vp[5][15]}}, vp[5]} +
                       {{16{vp[6][15]}}, vp[6]};

    reg  [2:0] ii, jj;
    reg  [5:0] vout;
    reg        busy = 1'b0, issuing = 1'b0, v1 = 1'b0, vlast = 1'b0;
    wire [2:0] nm1     = n - 3'd1;
    wire [5:0] ser_out = {ii, 3'b000} - ii + jj;

    always @(posedge clk) begin
        done <= 1'b0;
        v1   <= 1'b0;
        if (rst) begin
            busy <= 1'b0; issuing <= 1'b0;
        end else if (start && !busy) begin
            busy <= 1'b1; issuing <= 1'b1; ii <= 3'd0; jj <= 3'd0;
        end else if (busy) begin
            if (issuing) begin
                for (k = 0; k < 7; k = k + 1) begin
                    va[k] <= am[{ii, 3'b000} - ii + k];
                    vb[k] <= bm[7*k + jj];
                end
                v1 <= 1'b1; vout <= ser_out; vlast <= (ii == nm1) && (jj == nm1);
                if (jj == nm1) begin
                    jj <= 3'd0;
                    if (ii == nm1) issuing <= 1'b0; else ii <= ii + 3'd1;
                end else jj <= jj + 3'd1;
            end
            if (v1) begin
                cm[vout] <= vsum;
                if (vlast) begin busy <= 1'b0; done <= 1'b1; end
            end
        end
    end
endmodule
''',

    'rtl/mm_stub.sv': r'''module mm_unit (
    input  wire        clk, rst, start,
    input  wire [2:0]  n,
    input  wire        wr_a, wr_b,
    input  wire [2:0]  wr_word,
    input  wire [63:0] wr_data,
    input  wire [4:0]  rd_word,
    output wire [63:0] rd_data,
    output wire        done
);
    assign rd_data = 64'd0;
    assign done = 1'b0;
endmodule
''',

    'tools/build_10_branches.py': r'''import os
import subprocess

QUARTUS_SH = os.environ.get("QUARTUS_SH", r"E:\Quartus_23\quartus\bin64\quartus_sh.exe")
if not os.path.exists(QUARTUS_SH):
    QUARTUS_SH = "quartus_sh"

BRANCH_FILES = {
    "impl/mul-shiftadd":  ["../rtl/mul_shiftadd.sv",  "../rtl/div_stub.sv",      "../rtl/mm_stub.sv"],
    "impl/mul-booth4":    ["../rtl/mul_booth4.sv",    "../rtl/div_stub.sv",      "../rtl/mm_stub.sv"],
    "impl/mul-csa16":     ["../rtl/mul_csa16.sv",     "../rtl/div_stub.sv",      "../rtl/mm_stub.sv"],
    "impl/div-restoring": ["../rtl/mul_stub.sv",      "../rtl/div_restoring.sv", "../rtl/mm_stub.sv"],
    "impl/div-nonrest":   ["../rtl/mul_stub.sv",      "../rtl/div_nonrest.sv",   "../rtl/mm_stub.sv"],
    "impl/div-radix4":    ["../rtl/mul_stub.sv",      "../rtl/div_radix4.sv",    "../rtl/mm_stub.sv"],
    "impl/mm-rowpar":     ["../rtl/mul_stub.sv",      "../rtl/div_stub.sv",      "../rtl/mm_rowpar.sv", "../rtl/smul8.sv"],
    "impl/mm-serial":     ["../rtl/mul_stub.sv",      "../rtl/div_stub.sv",      "../rtl/mm_serial.sv", "../rtl/smul8.sv"],
    "impl/mm-vector":     ["../rtl/mul_stub.sv",      "../rtl/div_stub.sv",      "../rtl/mm_vector.sv", "../rtl/smul8.sv"],
    "main":              ["../rtl/mul_csa16.sv",     "../rtl/div_radix4.sv",    "../rtl/mm_rowpar.sv", "../rtl/smul8.sv"],
}


def run(cmd, cwd=None):
    print(f"> {' '.join(cmd)}")
    subprocess.run(cmd, cwd=cwd, check=True)


def write_qsf(unit_files):
    qsf_path = os.path.join("quartus", "jtag_alu.qsf")
    lines = [
        'set_global_assignment -name FAMILY "Cyclone IV E"\n',
        'set_global_assignment -name DEVICE EP4CE22F17C6\n',
        'set_global_assignment -name TOP_LEVEL_ENTITY jtag_alu_top\n',
        'set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files\n',
        'set_global_assignment -name NUM_PARALLEL_PROCESSORS ALL\n',
        'set_location_assignment PIN_R8 -to clk\n',
        'set_instance_assignment -name IO_STANDARD "3.3-V LVTTL" -to clk\n',
        'set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/jtag_alu_top.sv\n',
        'set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/alu_core.sv\n',
        'set_global_assignment -name SDC_FILE ../rtl/jtag_alu.sdc\n',
    ]
    for uf in unit_files:
        lines.append(f'set_global_assignment -name SYSTEMVERILOG_FILE {uf}\n')
    with open(qsf_path, "w", encoding="ascii") as f:
        f.writelines(lines)


def main():
    run(["git", "add", "."])
    subprocess.run(["git", "commit", "-m", "Base modular 9-variant RTL from source files"], check=False)

    for branch, unit_files in BRANCH_FILES.items():
        print(f"\n================ BUILDING BRANCH: {branch} ================")
        if branch != "main":
            subprocess.run(["git", "checkout", "-B", branch, "main"], check=True)
        else:
            run(["git", "checkout", "main"])

        write_qsf(unit_files)
        run([QUARTUS_SH, "--flow", "compile", "jtag_alu"], cwd="quartus")
        run([
            "git", "add", "-f",
            "quartus/jtag_alu.qsf",
            "quartus/output_files/jtag_alu.sof",
            "quartus/output_files/jtag_alu.map.rpt",
            "quartus/output_files/jtag_alu.flow.rpt",
            "quartus/output_files/jtag_alu.sta.summary",
        ])
        run(["git", "commit", "-m", f"Compile {branch} with {unit_files}"])
        run(["git", "tag", "-f", f"v-{branch.replace('/', '-')}"])
        run(["git", "checkout", "main"])

    print("\nAll 10 branches compiled cleanly!")


if __name__ == "__main__":
    main()
''',

    'host/jtag_driver.py': r'''import os
import subprocess
import tempfile

QUARTUS_PGM = os.environ.get("QUARTUS_PGM", r"E:\Quartus_23\quartus\bin64\quartus_pgm.exe")
QUARTUS_STP = os.environ.get("QUARTUS_STP", r"E:\Quartus_23\quartus\bin64\quartus_stp.exe")

WIDTH_MAP = {8: 0, 16: 1, 32: 2, 64: 3, 128: 4}
DIM_MAP   = {3: 0, 5: 1, 7: 2}
SIGNED_ID = 0xC0DEA1B200000002


def to_signed(value, bits):
    """Interpret the low `bits` bits of value as two's complement."""
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def sdivmod(a, b):
    """Quotient truncated towards zero; remainder has the sign of the dividend."""
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return q, a - q * b


def program_sof(sof_path="quartus/output_files/jtag_alu.sof"):
    subprocess.run([QUARTUS_PGM, "-m", "jtag", "-o", f"p;{sof_path}"], check=True)


class FPGAJtagClient:
    def _exec_tcl(self, ops):
        tcl = [
            'set usb [lindex [get_hardware_names] 0]',
            'set dev [lindex [get_device_names -hardware_name $usb] 0]',
            'open_device -hardware_name $usb -device_name $dev',
            'device_lock -timeout 5000',
        ]
        for kind, addr, val in ops:
            if kind == "W":
                ir = 0x80 | (addr & 0x7F)
                tcl.append(f'device_virtual_ir_shift -instance_index 0 -ir_value {ir} -no_captured_ir_value')
                tcl.append(f'device_virtual_dr_shift -instance_index 0 -length 64 -dr_value {val:016X} -value_in_hex -no_captured_dr_value')
            else:
                ir = addr & 0x7F
                tcl.append(f'device_virtual_ir_shift -instance_index 0 -ir_value {ir} -no_captured_ir_value')
                tcl.append('set r [device_virtual_dr_shift -instance_index 0 -length 64 -dr_value 0000000000000000 -value_in_hex]')
                tcl.append('puts "RD:$r"')
        tcl.extend(['device_unlock', 'close_device'])

        with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False) as tf:
            tf.write("\n".join(tcl))
            tcl_path = tf.name

        try:
            out = subprocess.check_output([QUARTUS_STP, "-t", tcl_path], text=True)
            return [int(line.split("RD:")[1].strip(), 16) for line in out.splitlines() if line.startswith("RD:")]
        finally:
            os.remove(tcl_path)

    def check_id(self):
        return self._exec_tcl([("R", 0x00, 0)])[0]

    def run_mul_div(self, op, a, b, width=128):
        # op: 0=MUL, 1=DIV. Operands are signed; res is the raw 256-bit register.
        wsel = WIDTH_MAP[width]
        mask = (1 << width) - 1
        a &= mask
        b &= mask
        ctrl = (1 << 16) | (wsel << 2) | (op & 0x3)

        ops = [
            ("W", 0x01, 1 << 31),                 # soft reset
            ("W", 0x10, a & 0xFFFFFFFFFFFFFFFF),
            ("W", 0x11, (a >> 64) & 0xFFFFFFFFFFFFFFFF),
            ("W", 0x12, b & 0xFFFFFFFFFFFFFFFF),
            ("W", 0x13, (b >> 64) & 0xFFFFFFFFFFFFFFFF),
            ("W", 0x01, ctrl),                    # start
            ("R", 0x02, 0),                       # status
            ("R", 0x03, 0),                       # cycles
            ("R", 0x14, 0), ("R", 0x15, 0), ("R", 0x16, 0), ("R", 0x17, 0),
        ]
        rds = self._exec_tcl(ops)
        status, cycles = rds[0], rds[1]
        res = rds[2] | (rds[3] << 64) | (rds[4] << 128) | (rds[5] << 192)
        return res, cycles, status

    def run_matmul(self, mat_a, mat_b, dim=7):
        ssel = DIM_MAP[dim]
        # Pad into fixed 7x7 layout (index = row*7 + col) as required by matmul7
        grid_a = [0] * 49
        grid_b = [0] * 49
        for r in range(dim):
            for c in range(dim):
                grid_a[r * 7 + c] = mat_a[r * dim + c] & 0xFF
                grid_b[r * 7 + c] = mat_b[r * dim + c] & 0xFF

        ops = [("W", 0x01, 1 << 31)]
        for w in range(7):
            wa = sum((grid_a[w * 8 + e] << (8 * e)) for e in range(8) if (w * 8 + e) < 49)
            wb = sum((grid_b[w * 8 + e] << (8 * e)) for e in range(8) if (w * 8 + e) < 49)
            ops.append(("W", 0x20 + w, wa))
            ops.append(("W", 0x30 + w, wb))

        ctrl = (1 << 16) | (ssel << 5) | 2
        ops.append(("W", 0x01, ctrl))
        ops.append(("R", 0x02, 0))
        ops.append(("R", 0x03, 0))
        for rw in range(25):
            ops.append(("R", 0x40 + rw, 0))

        rds = self._exec_tcl(ops)
        status, cycles = rds[0], rds[1]
        flat_c = []
        for word in rds[2:]:
            flat_c.append(to_signed(word, 32))
            flat_c.append(to_signed(word >> 32, 32))
        out_c = [flat_c[r * 7 + c] for r in range(dim) for c in range(dim)]
        return out_c, cycles, status
''',

    'host/profile_select.py': r'''import re, subprocess
from jtag_driver import FPGAJtagClient, program_sof, SIGNED_ID, to_signed, sdivmod

GROUPS = {
    "Multiplier": [
        ("impl/mul-shiftadd", "u_mul", "mul"),
        ("impl/mul-booth4",   "u_mul", "mul"),
        ("impl/mul-csa16",    "u_mul", "mul"),
    ],
    "Divider": [
        ("impl/div-restoring", "u_div", "div"),
        ("impl/div-nonrest",   "u_div", "div"),
        ("impl/div-radix4",    "u_div", "div"),
    ],
    "MatMul": [
        ("impl/mm-rowpar", "u_mm", "mm"),
        ("impl/mm-serial", "u_mm", "mm"),
        ("impl/mm-vector", "u_mm", "mm"),
    ],
}

def parse_reports(instance_name):
    total_chip_les, iso_les, iso_regs, jtag_les = 0, 0, 0, 0
    with open("quartus/output_files/jtag_alu.flow.rpt") as f:
        m = re.search(r"Total logic elements\s*;\s*([\d,]+)", f.read())
        if m:
            total_chip_les = int(m.group(1).replace(",", ""))

    with open("quartus/output_files/jtag_alu.map.rpt") as f:
        for line in f:
            if not line.lstrip().startswith(";"):
                continue
            parts = [p.strip() for p in line.split(";")]
            if not (len(parts) >= 6 and parts[2].split()[0].isdigit()):
                continue
            entity_col = parts[1].lstrip("| ").strip()
            le_val = int(parts[2].split()[0])
            reg_val = int(parts[4].split()[0]) if parts[4].split()[0].isdigit() else 0

            if "u_vjtag" in entity_col:
                jtag_les = le_val
            if f":{instance_name}" in entity_col:
                iso_les = le_val
                iso_regs = reg_val

    slack = 0.0
    with open("quartus/output_files/jtag_alu.sta.summary") as f:
        m = re.search(r"Slow 1200mV 85C Model Setup 'clk'\s+Slack : ([-\d.]+)", f.read())
        if m:
            slack = float(m.group(1))
    fmax = 1000.0 / (20.0 - slack) if not (slack >= 20.0) else 50.0
    return total_chip_les, iso_les, iso_regs, jtag_les, fmax

def main():
    client = FPGAJtagClient()
    winners = {}
    md_lines = [
        "# Signed FPGA ALU & 7x7 Matrix Accelerator — Hardware Profiling Report\n",
        "- **Target Device:** Cyclone IV E (`EP4CE22F17C6` — DE0-Nano @ 50 MHz)\n",
        "- **Resource Isolation:** Isolated Unit LEs (`Iso LEs`) extracted from `jtag_alu.map.rpt` hierarchy, excluding Virtual JTAG shell (`u_vjtag`).\n",
    ]

    for group, items in GROUPS.items():
        print(f"\n==================== {group.upper()} HARDWARE PROFILING ====================")
        md_lines.append(f"\n## {group} Comparison\n")
        if group in ("Multiplier", "Divider"):
            md_lines.append("| Branch | Isolated LEs | Registers | JTAG Shell LEs | Total Chip LEs | Fmax (MHz) | Cycles (8/16/32/64/128-bit) | 128b Latency (us) | Area-Delay (LE*cyc) |")
            md_lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
        else:
            md_lines.append("| Branch | Isolated LEs | Registers | JTAG Shell LEs | Total Chip LEs | Fmax (MHz) | Cycles (3x3/5x5/7x7) | 7x7 Latency (us) | Area-Delay (LE*cyc) |")
            md_lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")

        best_branch = None
        best_metric = (float("inf"), float("inf"))

        for branch, entity, mode in items:
            subprocess.run(["git", "checkout", branch], stdout=subprocess.DEVNULL, check=True)
            program_sof()
            assert client.check_id() == SIGNED_ID, f"ID check failed on {branch}"
            chip_les, iso_les, iso_regs, jtag_les, fmax = parse_reports(entity)

            if mode in ("mul", "div"):
                lat_map = {}
                for w in (8, 16, 32, 64, 128):
                    big = (1 << (w - 1)) - 13
                    small = (1 << (w // 2 - 1)) + 7
                    for a, b in ((big, small), (-big, small), (big, -small), (-big, -small)):
                        res, cyc, _ = client.run_mul_div(0 if mode == "mul" else 1, a, b, width=w)
                        if mode == "mul":
                            assert to_signed(res, 256) == a * b, f"MUL mismatch on {branch} ({w}b)"
                        else:
                            got = (to_signed(res, 128), to_signed(res >> 128, 128))
                            assert got == sdivmod(a, b), f"DIV mismatch on {branch} ({w}b)"
                    lat_map[w] = cyc

                lat_us = lat_map[128] * 0.020
                adp = iso_les * lat_map[128]
                # Primary concern: Performance (latency), secondary: Logic cost
                metric = (lat_map[128], iso_les)
                cyc_str = f"{lat_map[8]}/{lat_map[16]}/{lat_map[32]}/{lat_map[64]}/{lat_map[128]}"

                print(f"{branch:<18} | IsoLE={iso_les:>5} (JTAG={jtag_les:>3}, Chip={chip_les:>5}) | Fmax={fmax:>5.1f}MHz | Cycles={cyc_str} | ADP={adp}")
                md_lines.append(f"| `{branch}` | {iso_les} | {iso_regs} | {jtag_les} | {chip_les} | {fmax:.2f} | {cyc_str} | {lat_us:.3f} | {adp} |")
            else:
                lat_map = {}
                for d in (3, 5, 7):
                    ma = [(i % 9) - 4 for i in range(d * d)]
                    mb = [((i * 3) % 7) - 3 for i in range(d * d)]
                    mc, cyc, _ = client.run_matmul(ma, mb, dim=d)
                    ref = [sum(ma[r*d + k] * mb[k*d + c] for k in range(d)) for r in range(d) for c in range(d)]
                    assert mc == ref, f"MatMul mismatch on {branch} ({d}x{d})"
                    lat_map[d] = cyc

                lat_us = lat_map[7] * 0.020
                adp = iso_les * lat_map[7]
                # Primary concern: Performance AND Logic resource cost (Area-Delay Product)
                metric = (adp, lat_map[7])
                cyc_str = f"{lat_map[3]}/{lat_map[5]}/{lat_map[7]}"

                print(f"{branch:<18} | IsoLE={iso_les:>5} (JTAG={jtag_les:>3}, Chip={chip_les:>5}) | Fmax={fmax:>5.1f}MHz | Cycles={cyc_str} | ADP={adp}")
                md_lines.append(f"| `{branch}` | {iso_les} | {iso_regs} | {jtag_les} | {chip_les} | {fmax:.2f} | {cyc_str} | {lat_us:.3f} | {adp} |")

            if metric != best_metric and sorted([metric, best_metric])[0] == metric:
                best_metric = metric
                best_branch = branch

        winners[group] = best_branch
        print(f"--> SELECTED WINNER FOR {group.upper()}: {best_branch}")
        md_lines.append(f"\n**Selected Winner for {group}:** `{best_branch}`\n")

    # Also measure total integrated `main` branch resources
    subprocess.run(["git", "checkout", "main"], stdout=subprocess.DEVNULL, check=True)
    chip_les, _, _, jtag_les, fmax = parse_reports("u_core")
    md_lines.append("\n## Unified `main` Branch Summary\n")
    md_lines.append(f"- **Selected Units:** Multiplier = `{winners['Multiplier']}`, Divider = `{winners['Divider']}`, MatMul = `{winners['MatMul']}`\n")
    md_lines.append(f"- **Total Chip Logic Elements:** {chip_les} / 22,320 ({chip_les*100/22320:.1f}%)\n")
    md_lines.append(f"- **JTAG Shell Overhead (`u_vjtag`):** {jtag_les} LEs\n")
    md_lines.append(f"- **Worst-Case Fmax (Slow 85C):** {fmax:.2f} MHz\n")

    with open("profiling_report.md", "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")

    print("\nSaved full Markdown comparison tables to: profiling_report.md")
    print("Selected Architectures for `main`:", winners)

if __name__ == "__main__":
    main()


''',

    'host/run_demo.py': r'''from jtag_driver import FPGAJtagClient, SIGNED_ID, to_signed, sdivmod

# ==============================================================================
# EDIT YOUR CUSTOM DEMO INPUTS HERE
# ==============================================================================
OPERATION = "mul"         # Options: "mul", "div", "matmul"

# --- For Multiplier / Divider ---
WIDTH     = 32            # Options: 8, 16, 32, 64, 128
A         = -125000       # First operand, signed, within the WIDTH range
B         = 48000         # Second operand (decimal or 0x hex)

# --- For Matrix Multiplier ---
DIM       = 3             # Options: 3 (3x3), 5 (5x5), 7 (7x7)
MAT_A = [                 # Must have DIM x DIM integers (9, 25, or 49)
    1, -2, 3,
    -4, 5, -6,
    7, -8, 9,
]
MAT_B = [
    -9, 8, -7,
    6, -5, 4,
    3, 2, 1,
]
# ==============================================================================

def main():
    client = FPGAJtagClient()
    dev_id = client.check_id()
    assert dev_id == SIGNED_ID, f"Not the signed bitstream (ID 0x{dev_id:016X})"
    print(f"\n[Connected] FPGA Core ID: 0x{dev_id:016X}")

    if OPERATION in ("mul", "div"):
        lo, hi = -(1 << (WIDTH - 1)), (1 << (WIDTH - 1)) - 1
        assert lo <= A <= hi and lo <= B <= hi, f"Operands must be in [{lo}, {hi}]"
        op_code = 0 if OPERATION == "mul" else 1
        res, cyc, status = client.run_mul_div(op_code, A, B, width=WIDTH)
        print(f"Operation : {WIDTH}-bit {OPERATION.upper()}")
        print(f"Inputs    : A = {A} | B = {B}")
        if OPERATION == "div":
            if status & 0x4:
                print("Result    : ERROR (Divide-by-zero flag asserted!)")
            else:
                q = to_signed(res, 128)
                r = to_signed(res >> 128, 128)
                eq, er = sdivmod(A, B)
                print(f"Result    : Quotient = {q}, Remainder = {r}")
                print(f"Expected  : Quotient = {to_signed(eq, WIDTH)}, Remainder = {er}")
        else:
            print(f"Result    : {to_signed(res, 256)}")
            print(f"Expected  : {A * B}")
        print(f"Latency   : {cyc} clock cycles ({cyc * 20} ns @ 50 MHz)\n")

    elif OPERATION == "matmul":
        assert all(-128 <= v <= 127 for v in MAT_A + MAT_B), "Elements must be signed 8-bit"
        assert len(MAT_A) == DIM * DIM and len(MAT_B) == DIM * DIM, f"Matrices must have {DIM*DIM} elements!"
        mc, cyc, _ = client.run_matmul(MAT_A, MAT_B, dim=DIM)
        ref = [sum(MAT_A[r*DIM + k] * MAT_B[k*DIM + c] for k in range(DIM)) for r in range(DIM) for c in range(DIM)]
        print(f"Operation : {DIM}x{DIM} Matrix Multiplication")
        print(f"Latency   : {cyc} clock cycles ({cyc * 0.020:.3f} us @ 50 MHz) | Verified: {mc == ref}")
        print("Output Matrix C:")
        for r in range(DIM):
            print("  ", [mc[r*DIM + c] for c in range(DIM)])
        print()

if __name__ == "__main__":
    main()''',

    'sim/tb_alu_full.sv': r'''`timescale 1ns / 1ps

module tb_alu_full;
    logic        clk = 0;
    logic        wr_en = 0;
    logic [6:0]  wr_addr = 0;
    logic [63:0] wr_data = 0;
    logic [6:0]  rd_addr = 0;
    wire  [63:0] rd_data;

    always #10 clk = ~clk;

    alu_core dut (
        .clk     (clk),
        .wr_en   (wr_en),
        .wr_addr (wr_addr),
        .wr_data (wr_data),
        .rd_addr (rd_addr),
        .rd_data (rd_data)
    );

    task automatic reg_write(input [6:0] addr, input [63:0] data);
        begin
            @(posedge clk);
            wr_en   <= 1'b1;
            wr_addr <= addr;
            wr_data <= data;
            @(posedge clk);
            wr_en   <= 1'b0;
        end
    endtask

    task automatic reg_read(input [6:0] addr, output [63:0] data);
        begin
            rd_addr = addr;
            #1;
            data = rd_data;
        end
    endtask

    task automatic wait_done(output [31:0] cyc, output [2:0] status);
        logic [63:0] st, c;
        begin
            @(posedge clk);
            reg_read(7'h02, st);
            while (st[0] == 1'b1) begin
                @(posedge clk);
                reg_read(7'h02, st);
            end
            reg_read(7'h03, c);
            cyc    = c[31:0];
            status = st[2:0];
        end
    endtask

    byte signed mat_a [0:48];
    byte signed mat_b [0:48];
    int signed  mat_ref [0:48];

    // Sign-extend the low n bits of v to 128 bits.
    function automatic [127:0] sext(input [127:0] v, input int n);
        logic [127:0] m;
        begin
            m    = (n == 128) ? {128{1'b1}} : ((128'd1 << n) - 128'd1);
            sext = v[n-1] ? (v | ~m) : (v & m);
        end
    endfunction

    // Operand pairs: mixed signs, both negative, -1, most negative value.
    function automatic [127:0] pick_a(input int t, input int n);
        case (t)
            0: pick_a = sext(128'h7EDCBA98_76543210_11223344_55667789, n);
            1: pick_a = -sext(128'h11223344_55667788_99AABBCC_DDEEFF35, n);
            2: pick_a = sext(128'h6BCDEF01_23456789_F0E1D2C3_B4A59687, n);
            3: pick_a = {128{1'b1}};
            4: pick_a = sext(128'd1 << (n - 1), n);
            default: pick_a = sext(128'd1 << (n - 1), n);
        endcase
        pick_a = sext(pick_a, n);
    endfunction

    function automatic [127:0] pick_b(input int t, input int n);
        case (t)
            0: pick_b = 128'h00000000_00001357_00000000_0000009B;
            1: pick_b = 128'h00000000_00000000_00000000_00000007;
            2: pick_b = -128'h00000000_00000000_00000000_0000000B;
            3: pick_b = -128'h00000000_00000000_00000000_00000005;
            4: pick_b = {128{1'b1}};
            default: pick_b = sext(128'd1 << (n - 1), n);
        endcase
        pick_b = sext(pick_b, n);
    endfunction

    initial begin
        logic [63:0]  r0, r1, r2, r3, id_val, wa, wb, rd_w;
        logic signed [127:0] op_a, op_b;
        logic signed [255:0] ext_a, ext_b;
        logic [127:0] exp_q, exp_r, got_q, got_r;
        logic [255:0] exp_p, got_p;
        int           t;
        logic [31:0]  cyc, ctrl_word;
        logic [2:0]   st;
        int           w, width_bits, d, idx, r, c, k, ssel, sum, word, e, flat_i;
        int signed    got_c;

        $display("==========================================================");
        $display("   STARTING CYCLE-ACCURATE MODELSIM RTL VERIFICATION      ");
        $display("==========================================================");

        #20;
        reg_read(7'h00, id_val);
        if (id_val !== 64'hC0DEA1B200000002) begin
            $display("FAIL: ID mismatch! Got %h", id_val);
            $finish;
        end
        $display("[PASS] Core ID Verified: 0x%h", id_val);

`ifdef TEST_MUL
        for (w = 0; w < 5; w++) begin
            width_bits = 8 << w;
            for (t = 0; t < 6; t++) begin
                op_a  = pick_a(t, width_bits);
                op_b  = pick_b(t, width_bits);
                ext_a = op_a;                 // signed assignment sign-extends
                ext_b = op_b;
                exp_p = ext_a * ext_b;

                reg_write(7'h01, 64'h8000_0000);
                reg_write(7'h10, op_a[63:0]);   reg_write(7'h11, op_a[127:64]);
                reg_write(7'h12, op_b[63:0]);   reg_write(7'h13, op_b[127:64]);

                ctrl_word = (32'd1 << 16) | (w << 2) | 32'd0;
                reg_write(7'h01, {32'd0, ctrl_word});
                wait_done(cyc, st);

                reg_read(7'h14, r0); reg_read(7'h15, r1);
                reg_read(7'h16, r2); reg_read(7'h17, r3);
                got_p = {r3, r2, r1, r0};

                if (got_p !== exp_p) begin
                    $display("FAIL [MUL %0d-bit case %0d]: Got %h != Exp %h", width_bits, t, got_p, exp_p);
                    $finish;
                end
            end
            $display("[PASS] MUL %3d-bit | Cycles = %3d (%0d ns) | 6 signed cases", width_bits, cyc, cyc * 20);
        end
`endif

`ifdef TEST_DIV
        for (w = 0; w < 5; w++) begin
            width_bits = 8 << w;
            for (t = 0; t < 6; t++) begin
                op_a  = pick_a(t, width_bits);
                op_b  = pick_b(t, width_bits);
                exp_q = op_a / op_b;          // truncates towards zero
                exp_q = sext(exp_q, width_bits);   // most negative / -1 wraps
                exp_r = op_a % op_b;          // sign follows the dividend
                exp_r = sext(exp_r, width_bits);

                reg_write(7'h01, 64'h8000_0000);
                reg_write(7'h10, op_a[63:0]);   reg_write(7'h11, op_a[127:64]);
                reg_write(7'h12, op_b[63:0]);   reg_write(7'h13, op_b[127:64]);

                ctrl_word = (32'd1 << 16) | (w << 2) | 32'd1;
                reg_write(7'h01, {32'd0, ctrl_word});
                wait_done(cyc, st);

                reg_read(7'h14, r0); reg_read(7'h15, r1);
                reg_read(7'h16, r2); reg_read(7'h17, r3);
                got_q = {r1, r0};
                got_r = {r3, r2};

                if (got_q !== exp_q || got_r !== exp_r || st[2] !== 1'b0) begin
                    $display("FAIL [DIV %0d-bit case %0d]: Got Q=%h R=%h | Exp Q=%h R=%h",
                             width_bits, t, got_q, got_r, exp_q, exp_r);
                    $finish;
                end
            end
            $display("[PASS] DIV %3d-bit | Cycles = %3d (%0d ns) | 6 signed cases", width_bits, cyc, cyc * 20);
        end

        reg_write(7'h01, 64'h8000_0000);
        reg_write(7'h10, 64'd500); reg_write(7'h11, 64'd0);
        reg_write(7'h12, 64'd0);   reg_write(7'h13, 64'd0);
        reg_write(7'h01, {32'd0, (32'd1 << 16) | (32'd1 << 2) | 32'd1});
        wait_done(cyc, st);
        if (st[2] !== 1'b1) begin
            $display("FAIL: Divide-by-zero flag (status[2]) was not asserted!");
            $finish;
        end
        $display("[PASS] DIV-BY-ZERO Flag Verified (status[2] = 1)");
`endif

`ifdef TEST_MM
        for (ssel = 0; ssel < 3; ssel++) begin
            d = (ssel == 0) ? 3 : (ssel == 1) ? 5 : 7;
            for (idx = 0; idx < 49; idx++) begin
                mat_a[idx] = 0; mat_b[idx] = 0; mat_ref[idx] = 0;
            end
            for (r = 0; r < d; r++) begin
                for (c = 0; c < d; c++) begin
                    mat_a[r*7 + c] = 8'(r*3 + c - 8);
                    mat_b[r*7 + c] = 8'(c*2 - r - 3);
                end
            end
            for (r = 0; r < d; r++) begin
                for (c = 0; c < d; c++) begin
                    sum = 0;
                    for (k = 0; k < d; k++)
                        sum += int'(mat_a[r*7 + k]) * int'(mat_b[k*7 + c]);
                    mat_ref[r*7 + c] = sum;
                end
            end
            // Extreme element values in the first row/column
            mat_a[0] = -8'sd128; mat_b[0] = -8'sd128;
            for (c = 0; c < d; c++) begin
                sum = 0;
                for (k = 0; k < d; k++) sum += int'(mat_a[k]) * int'(mat_b[k*7 + c]);
                mat_ref[c] = sum;
            end
            for (r = 1; r < d; r++) begin
                sum = 0;
                for (k = 0; k < d; k++) sum += int'(mat_a[r*7 + k]) * int'(mat_b[k*7]);
                mat_ref[r*7] = sum;
            end

            reg_write(7'h01, 64'h8000_0000);
            for (word = 0; word < 7; word++) begin
                wa = 0; wb = 0;
                for (e = 0; e < 8; e++) begin
                    if ((word*8 + e) < 49) begin
                        wa[8*e +: 8] = mat_a[word*8 + e];
                        wb[8*e +: 8] = mat_b[word*8 + e];
                    end
                end
                reg_write(7'h20 + word[6:0], wa);
                reg_write(7'h30 + word[6:0], wb);
            end

            ctrl_word = (32'd1 << 16) | (ssel << 5) | 32'd2;
            reg_write(7'h01, {32'd0, ctrl_word});
            wait_done(cyc, st);

            for (r = 0; r < d; r++) begin
                for (c = 0; c < d; c++) begin
                    flat_i = r*7 + c;
                    reg_read(7'h40 + (flat_i >> 1), rd_w);
                    got_c = flat_i[0] ? rd_w[63:32] : rd_w[31:0];
                    if (got_c !== mat_ref[flat_i]) begin
                        $display("FAIL [MatMul %0dx%0d at (%0d,%0d)]: Got %0d != Exp %0d",
                                 d, d, r, c, got_c, mat_ref[flat_i]);
                        $finish;
                    end
                end
            end
            $display("[PASS] MATMUL %0dx%0d | Cycles = %3d (%0d ns) | All %0d elements matched!",
                     d, d, cyc, cyc * 20, d * d);
        end
`endif

        $display("==========================================================");
        $display("   ALL ACTIVE BRANCH TESTS PASSED IN MODELSIM!            ");
        $display("==========================================================");
        $finish;
    end
endmodule


''',

    'sim/run_sim.py': r'''import os, re, subprocess, sys

VSIM_DIR = os.environ.get("MODELSIM_BIN", r"E:\Lab_5\modelsim_ase\win32aloem")
VLIB = os.path.join(VSIM_DIR, "vlib.exe") if os.path.exists(VSIM_DIR) else "vlib"
VLOG = os.path.join(VSIM_DIR, "vlog.exe") if os.path.exists(VSIM_DIR) else "vlog"
VSIM = os.path.join(VSIM_DIR, "vsim.exe") if os.path.exists(VSIM_DIR) else "vsim"

WAVE_DO = """onerror {resume}
quietly WaveActivateNextPane {} 0

add wave -noupdate -divider {Clock & Register Bus}
add wave -noupdate -color Cyan /tb_alu_full/dut/clk
add wave -noupdate -color Yellow /tb_alu_full/dut/wr_en
add wave -noupdate -radix hexadecimal /tb_alu_full/dut/wr_addr
add wave -noupdate -radix hexadecimal /tb_alu_full/dut/wr_data
add wave -noupdate -radix hexadecimal /tb_alu_full/dut/rd_addr
add wave -noupdate -radix hexadecimal /tb_alu_full/dut/rd_data

add wave -noupdate -divider {Control, Config & Status Registers}
add wave -noupdate -radix hexadecimal /tb_alu_full/dut/ctrl
add wave -noupdate -radix unsigned /tb_alu_full/dut/op
add wave -noupdate -radix unsigned /tb_alu_full/dut/wsel
add wave -noupdate -radix unsigned /tb_alu_full/dut/nsz
add wave -noupdate -color Orange /tb_alu_full/dut/start_p
add wave -noupdate -color Magenta /tb_alu_full/dut/busy
add wave -noupdate -color Green /tb_alu_full/dut/done_lvl
add wave -noupdate -color Red /tb_alu_full/dut/div0_r
add wave -noupdate -radix unsigned /tb_alu_full/dut/cycles

add wave -noupdate -divider {128-bit Operands & 256-bit Result}
add wave -noupdate -radix hexadecimal /tb_alu_full/dut/opa
add wave -noupdate -radix hexadecimal /tb_alu_full/dut/opb
add wave -noupdate -radix hexadecimal /tb_alu_full/dut/result

add wave -noupdate -divider {Unit Handshakes (MUL / DIV / MATMUL)}
add wave -noupdate /tb_alu_full/dut/st_mul
add wave -noupdate /tb_alu_full/dut/d_mul
add wave -noupdate /tb_alu_full/dut/st_div
add wave -noupdate /tb_alu_full/dut/d_div
add wave -noupdate /tb_alu_full/dut/st_mm
add wave -noupdate /tb_alu_full/dut/d_mm

TreeUpdate [SetDefaultTree]
configure wave -namecolwidth 230
configure wave -valuecolwidth 180
configure wave -signalnamewidth 1
configure wave -timelineunits ns
run -all
wave zoom full
"""

def get_active_rtl_and_defines():
    files, defines = [], []
    with open("quartus/jtag_alu.qsf") as f:
        for line in f:
            m = re.search(r"SYSTEMVERILOG_FILE\s+(\.\./rtl/\S+\.sv)", line)
            if m and "jtag_alu_top.sv" not in m.group(1):
                rel = os.path.normpath(os.path.join("quartus", m.group(1)))
                files.append(rel)
                base = os.path.basename(rel)
                if base.startswith("mul_") and base != "mul_stub.sv":
                    defines.append("+define+TEST_MUL")
                elif base.startswith("div_") and base != "div_stub.sv":
                    defines.append("+define+TEST_DIV")
                elif base.startswith("mm_") and base != "mm_stub.sv":
                    defines.append("+define+TEST_MM")
    return files, defines

def main():
    gui_mode = "--gui" in sys.argv
    os.makedirs("sim/work", exist_ok=True)
    rtl_files, defines = get_active_rtl_and_defines()
    print("Compiling RTL:", rtl_files)
    print("Active Tests :", defines)

    subprocess.run([VLIB, "sim/work"], check=True)
    subprocess.run([VLOG, "-sv", "-work", "sim/work"] + defines + rtl_files + ["sim/tb_alu_full.sv"], check=True)

    if gui_mode:
        do_path = os.path.join("sim", "wave.do")
        with open(do_path, "w") as f:
            f.write(WAVE_DO)
        subprocess.run([VSIM, "-lib", "sim/work", "tb_alu_full", "-do", do_path], check=True)
    else:
        subprocess.run([VSIM, "-c", "-lib", "sim/work", "tb_alu_full", "-do", "run -all; quit -f"], check=True)

if __name__ == "__main__":
    main()
''',

    'quartus/jtag_alu.qsf': r'''set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE EP4CE22F17C6
set_global_assignment -name TOP_LEVEL_ENTITY jtag_alu_top
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name NUM_PARALLEL_PROCESSORS ALL
set_location_assignment PIN_R8 -to clk
set_instance_assignment -name IO_STANDARD "3.3-V LVTTL" -to clk
set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/jtag_alu_top.sv
set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/alu_core.sv
set_global_assignment -name SDC_FILE ../rtl/jtag_alu.sdc
set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/mul_csa16.sv
set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/div_radix4.sv
set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/mm_rowpar.sv
set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/smul8.sv

set_global_assignment -name LAST_QUARTUS_VERSION "23.1std.0 Lite Edition"''',

}

for path, content in FILES.items():
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)

print(f"Generated all {len(FILES)} files of the signed design.")
