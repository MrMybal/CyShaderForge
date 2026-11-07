#include <spirv_reflect.h>
#include <json.hpp>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>
using json=nlohmann::json;
static json block(const SpvReflectBlockVariable& value) {
    json result={{"name",value.name?value.name:""},{"offset",value.offset},{"absolute_offset",value.absolute_offset},
      {"size",value.size},{"padded_size",value.padded_size},{"array_stride",value.array.stride},
      {"scalar_width",value.numeric.scalar.width},{"components",value.numeric.vector.component_count},
      {"matrix_rows",value.numeric.matrix.row_count},{"matrix_columns",value.numeric.matrix.column_count},
      {"matrix_stride",value.numeric.matrix.stride},{"flags",value.type_description?value.type_description->type_flags:0}};
    result["dimensions"]=json::array();
    for(uint32_t i=0;i<value.array.dims_count;++i)result["dimensions"].push_back(value.array.dims[i]);
    result["members"]=json::array();
    for(uint32_t i=0;i<value.member_count;++i)result["members"].push_back(block(value.members[i]));
    return result;
}
int main(int argc,char** argv) {
    try {
        if(argc!=2)throw std::runtime_error("Usage: cysf-spirv-inspect FILE.spv");
        std::ifstream file(argv[1],std::ios::binary|std::ios::ate);
        if(!file)throw std::runtime_error("Cannot read SPIR-V");
        const auto length=file.tellg();
        if(length<20||length>64*1024*1024||length%4)throw std::runtime_error("Invalid SPIR-V size");
        std::vector<uint32_t> data(static_cast<size_t>(length)/4);file.seekg(0);file.read(reinterpret_cast<char*>(data.data()),length);
        SpvReflectShaderModule module{};
        if(!file||spvReflectCreateShaderModule(static_cast<size_t>(length),data.data(),&module)!=SPV_REFLECT_RESULT_SUCCESS)
            throw std::runtime_error("Invalid SPIR-V module");
        json result={{"ok",true},{"entry",module.entry_point_name?module.entry_point_name:""},{"bindings",json::array()}};
        for(uint32_t i=0;i<module.descriptor_binding_count;++i) {
            const auto& binding=module.descriptor_bindings[i];
            result["bindings"].push_back({{"name",binding.name?binding.name:""},{"set",binding.set},{"binding",binding.binding},
              {"count",binding.count},{"descriptor_type",binding.descriptor_type},{"resource_type",binding.resource_type},
              {"image_dim",binding.image.dim},{"image_arrayed",binding.image.arrayed},{"image_ms",binding.image.ms},
              {"block",block(binding.block)}});
        }
        spvReflectDestroyShaderModule(&module);std::cout<<result.dump()<<std::endl;return 0;
    } catch(const std::exception& error) {std::cout<<json({{"ok",false},{"error",error.what()}}).dump()<<std::endl;return 1;}
}
