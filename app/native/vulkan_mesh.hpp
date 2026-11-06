#pragma once
// Compare payload structure shapes across separately compiled task/mesh modules.
// IDs and member names do not affect ABI; scalar widths, signedness and arrays do.
static json mesh_payload_signature(const std::vector<uint32_t>& words,SpvStorageClass storage=SpvStorageClassTaskPayloadWorkgroupEXT) {
    struct Type { SpvOp op; std::vector<uint32_t> args; }; std::map<uint32_t,Type> types; std::map<uint32_t,uint64_t> constants; std::vector<uint32_t> variables;
    for(size_t at=5;at<words.size();) {
        uint32_t n=words[at]>>16; auto op=SpvOp(words[at]&0xffff); if(!n||at+n>words.size()) throw std::runtime_error("Malformed payload SPIR-V");
        if(op==SpvOpTypeBool||op==SpvOpTypeInt||op==SpvOpTypeFloat||op==SpvOpTypeVector||op==SpvOpTypeMatrix||op==SpvOpTypeArray||op==SpvOpTypeStruct||op==SpvOpTypePointer) types.emplace(words[at+1],Type{op,{words.begin()+at+2,words.begin()+at+n}});
        if(op==SpvOpConstant&&n>=4) constants[words[at+2]]=uint64_t(words[at+3])|(n>=5?uint64_t(words[at+4])<<32:0);
        if(op==SpvOpVariable&&n>=4&&words[at+3]==uint32_t(storage)) variables.push_back(words[at+1]); at+=n;
    }
    std::function<json(uint32_t,int)> signature=[&](uint32_t id,int depth)->json {
        if(depth>32||!types.contains(id)) throw std::runtime_error("Unsupported mesh payload type"); auto& t=types.at(id); auto& a=t.args;
        if(t.op==SpvOpTypePointer) return signature(a.at(1),depth+1);
        if(t.op==SpvOpTypeBool||t.op==SpvOpTypeInt||t.op==SpvOpTypeFloat) return json::array({uint32_t(t.op),a});
        if(t.op==SpvOpTypeVector||t.op==SpvOpTypeMatrix) return json::array({uint32_t(t.op),a.at(1),signature(a.at(0),depth+1)});
        if(t.op==SpvOpTypeArray) { if(!constants.contains(a.at(1))) throw std::runtime_error("Payload requires static array lengths"); return json::array({uint32_t(t.op),constants.at(a[1]),signature(a[0],depth+1)}); }
        json result=json::array({uint32_t(t.op)}); for(auto member:a) result.push_back(signature(member,depth+1)); return result;
    };
    json result=json::array(); for(auto variable:variables) result.push_back(signature(variable,0)); return result;
}
