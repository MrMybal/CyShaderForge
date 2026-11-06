struct Vertex { float4 position:SV_Position; };
[outputtopology("triangle")][numthreads(1,1,1)]
void main(out vertices Vertex output[3],out indices uint3 triangles[1]) {
 SetMeshOutputCounts(3,1); output[0].position=float4(-1,-1,0,1); output[1].position=float4(-1,3,0,1); output[2].position=float4(3,-1,0,1); triangles[0]=uint3(0,1,2); }
