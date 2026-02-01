#!/usr/bin/env python3
from binaryninja import (
    TypeClass,
    Type,
    QualifiedName,
    PointerType,
    ArrayType,
    StructureType,
    EnumerationType, BinaryView, StructureMember, TokenEscapingType, NamedTypeReferenceType, FunctionType,
)
from reshare import ReshDataType, ReshDataTypeContent, ReshEnumMember, ReshFunctionArgument
from reshare.helpers import (
    ReshDataTypePy,
    ReshDataTypeContentPrimitivePy,
    ReshDataTypeContentPointerPy,
    ReshDataTypeContentArrayPy,
    ReshStructureMemberPy,
    ReshDataTypeContentStructurePy,
    ReshDataTypeContentEnumPy, ResharePy, ReshHelperException, ReshDataTypeContentFunctionPy,
)
from typing import cast
import json
import logging
import os

# -----------------------------------------------------------------------------

LOG_FILE = "/tmp/reshare.log"
LOG_LEVEL = logging.DEBUG
EXPORT_PATH = "/tmp/reshare.json"

# -----------------------------------------------------------------------------

logger = logging.getLogger("binary-ninja-export")

log_fmt = logging.Formatter("[%(levelname)s](%(asctime)s) %(message)s")
handlers : list[logging.Handler]= [
    logging.StreamHandler(),
]

if LOG_FILE is not None:
    handlers.append(logging.FileHandler(LOG_FILE))

logger.handlers.clear()
logger.setLevel(LOG_LEVEL)
for h in handlers:
    h.setLevel(LOG_LEVEL)
    h.setFormatter(log_fmt)
    logger.addHandler(h)

logger.info("Starting export...")

RESH_TYPE_CACHE: dict[str, ReshDataType] = {}

def get_type_name(type_obj: Type):
    # TODO review
    type_str=type_obj.get_string(escaping=TokenEscapingType.ReplaceInvalidCharsEscapingType)
    parts=type_str.split(" ")
    if len(parts)>1:
        return parts[1]
    return type_str

def reshare_from_ninja_type(type_obj: Type, type_name: None|str = None) -> ReshDataType:
    if type_name is None:
        type_name=get_type_name(type_obj)

    if type_name in RESH_TYPE_CACHE:
        logger.debug(f"Returning '{type_name}' from cache")
        return RESH_TYPE_CACHE[type_name]
    if not isinstance(type_name, str):
        raise ReshHelperException(f"Invalid type name type! '{type_name}'")

    logger.debug(f"Constructing new REshare type for '{type_name}'")

    ret = ReshDataTypePy(name=type_name, size=type_obj.width, content=None)
    content: ReshDataTypeContent = ReshDataTypeContentPrimitivePy()

    # Void, Bool, Integer, Float, Structure, Enumeration, Pointer, Array, Function, VarArgs, Value, NamedTypeReference, WideCharType
    tc = type_obj.type_class
    if tc == TypeClass.StructureTypeClass:
        logger.debug(f"Creating structure '{type_name}'")
        struct_obj: StructureType = cast(StructureType, type_obj)
        members = []
        for inherited_member in struct_obj.members_including_inherited(bv):
            member: StructureMember = inherited_member.member
            logger.debug(f"- Creating structure member {member.type} {member.name}")
            resh_member_type = reshare_from_ninja_type(member.type)
            resh_member = ReshStructureMemberPy(
                name=member.name, type=resh_member_type.name, offset=member.offset
            )
            members.append(resh_member)
        # TODO handle unions
        content = ReshDataTypeContentStructurePy(members=members)
    elif tc in [
        TypeClass.VoidTypeClass,
        TypeClass.BoolTypeClass,
        TypeClass.IntegerTypeClass,
        TypeClass.FloatTypeClass,
    ]:
        logger.debug(f"Creating primitive type '{type_name}'")
        content = ReshDataTypeContentPrimitivePy()
    elif tc == TypeClass.ArrayTypeClass:
        logger.debug(f"Creating array '{type_name}'")
        array_obj: ArrayType = cast(ArrayType, type_obj)
        target_type = reshare_from_ninja_type(array_obj.element_type)
        content = ReshDataTypeContentArrayPy(
            base_type=target_type.name, length=array_obj.count
        )
    elif tc == TypeClass.VarArgsTypeClass:
        prefix = "[vararg]"
        logger.warning(f"Skipping vararg type '{type_name}'")
        return None
    elif tc == TypeClass.ValueTypeClass:
        prefix = "[value]"
        logger.warning(f"Unhandled ValueTypeClass '{type_name}'")
    elif tc == TypeClass.NamedTypeReferenceClass:
        prefix = "[ref]"
        # TODO implement type aliases to avoid duplicate types
        logger.debug(f"Creating type reference '{type_name}'")
        typeref_obj:NamedTypeReferenceType = cast(NamedTypeReferenceType, type_obj)
        target_type=typeref_obj.target(bv)
        resh_ref_type=reshare_from_ninja_type(target_type,type_name)
        if type_name != get_type_name(target_type):
            RESH_TYPE_CACHE[type_name]=resh_ref_type
        return resh_ref_type
    elif tc == TypeClass.WideCharTypeClass:
        prefix = "[wchar]"
        logger.warning(f"Unhandled WideCharType '{type_name}'")
    elif tc == TypeClass.EnumerationTypeClass:
        logger.debug(f"Creating enum '{type_name}'")
        enum_obj: EnumerationType = cast(EnumerationType, type_obj)
        members = []
        for m in enum_obj.members:
            resh_enum_member = ReshEnumMember(name=m.name, value=m.value)
            members.append(resh_enum_member)
        base_type_name = f"resh_ebase_{type_name}"
        resh_base_type = ReshDataTypePy(
            name=base_type_name,
            size=type_obj.width,
            content=ReshDataTypeContentPrimitivePy(),
        )
        content = ReshDataTypeContentEnumPy(base_type=resh_base_type, members=members)
        RESH_TYPE_CACHE[base_type_name] = resh_base_type
    elif tc == TypeClass.FunctionTypeClass:
        func_obj: FunctionType = cast(FunctionType, type_obj)
        resh_ret_type=reshare_from_ninja_type(func_obj.return_value)
        arguments=[]
        for arg in func_obj.parameters:
            resh_arg_type=reshare_from_ninja_type(arg.type)
            resh_arg=ReshFunctionArgument(type=resh_arg_type.name, name=arg.name)
            arguments.append(resh_arg)
        content=ReshDataTypeContentFunctionPy(return_type=resh_ret_type.name, arguments=arguments)
    elif tc == TypeClass.PointerTypeClass:
        logger.debug(f"Creating pointer '{type_name}'")
        pointer_obj: PointerType = cast(PointerType, type_obj)
        RESH_TYPE_CACHE[type_name]=ret
        target_type = reshare_from_ninja_type(pointer_obj.target)
        content = ReshDataTypeContentPointerPy(target_type=target_type.name)
    else:
        logger.warning(f"Unknown type class {tc} for '{type_name}'")
        prefix = "[other]"

    ret.content = content

    RESH_TYPE_CACHE[type_name] = ret
    return ret


def list_all_types(bv):
    # The type container holds every type defined for this database
    container = bv.type_container

    # Sorted output for readability
    for name in sorted(container.types.keys(), key=str):
        type_name, type_obj = container.types[name]
        # Skip if somehow absent
        if type_name is None or len(type_name)==0:
            logger.warning(f"No type name for {type_obj}")
        if type_obj is None:
            logger.warning("Type object is None!")
            continue
        resh_type=reshare_from_ninja_type(type_obj, str(type_name))
        logger.info(f"Processed {resh_type.name}")


def main(bv:BinaryView):
    export=ResharePy(project_name=os.path.basename(bv.file.filename), )
    list_all_types(bv)
    export.data_types.extend([v for _, v in RESH_TYPE_CACHE.items()])
    with open(EXPORT_PATH, "w") as out:
        out.write(json.dumps(export.to_json_data(), indent=2))

    logger.info(f"{EXPORT_PATH} written")

# When run inside the Binary Ninja console `bv` is pre-defined
if __name__ == "__main__":
    main(bv)
