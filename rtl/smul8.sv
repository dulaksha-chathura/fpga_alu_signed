// Signed 8x8 array multiplier. Row 7 has weight -2^7, so it is subtracted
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
