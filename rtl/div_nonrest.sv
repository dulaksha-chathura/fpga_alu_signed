module div_unit (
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
