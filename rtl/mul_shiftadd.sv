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
