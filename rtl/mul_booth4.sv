module mul_unit (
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
