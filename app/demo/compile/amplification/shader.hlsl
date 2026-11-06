struct Payload { uint value; }; groupshared Payload payload;
[numthreads(1,1,1)] void main() { payload.value=1; DispatchMesh(1,1,1,payload); }
