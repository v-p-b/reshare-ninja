#!/usr/bin/env python3
import re

from binaryninja import (
    TypeClass,
    Type,
    QualifiedName,
    PointerType,
    ArrayType,
    StructureType,
    EnumerationType,
    BinaryView,
    StructureMember,
    TokenEscapingType,
    NamedTypeReferenceType,
    FunctionType,
    SymbolType,
    TypeContainer,
    demangle_generic,
    CoreSymbol,
)
from reshare import (
    ReshDataType,
    ReshDataTypeContent,
    ReshEnumMember,
    ReshFunctionArgument,
    ReshAddress,
    ReshSymbol,
    ReshDataTypeContentFunction,
)
from reshare.helpers import (
    ReshDataTypePy,
    ReshDataTypeContentPrimitivePy,
    ReshDataTypeContentPointerPy,
    ReshDataTypeContentArrayPy,
    ReshStructureMemberPy,
    ReshDataTypeContentStructurePy,
    ReshDataTypeContentEnumPy,
    ResharePy,
    ReshHelperException,
    ReshDataTypeContentFunctionPy,
    ReshSymbolPy,
    ReshFunctionArgumentPy,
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
handlers: list[logging.Handler] = [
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
RESH_FUNC_SYM_CACHE: dict[Type, ReshDataType] = {}

resh_unique_id = 0


def get_id():
    global resh_unique_id
    ret = resh_unique_id
    resh_unique_id += 1
    return ret


class ReshNinjaException(Exception):
    pass


type_name_re = re.compile(r"^[A-Za-z0-9_]+$")
type_name_invalid = re.compile(r"[^A-Za-z0-9_]+")


def canonize_type_name(type_str: str) -> str:
    if type_name_re.match(type_str) is None:
        logger.debug(f"Normalizing {type_str}")
        type_str = type_name_invalid.sub("_", type_str)
    logger.debug(f">>> Type str: '{type_str}'")
    return type_str


def get_type_name(type_obj: Type) -> str | None:
    # TODO Is seriously don't like this code but currently see no other way to get normalized names
    logger.debug(f"---- TYPE CLASS: {type_obj.type_class}")
    if type_obj.type_class == TypeClass.FunctionTypeClass:
        logger.debug("------- FunctionTypeClass ----------")
        return None

    for token in type_obj.get_tokens():
        logger.debug(f"-------- {token.type} {token.text}")

    type_str = type_obj.get_string(
        escaping=TokenEscapingType.ReplaceInvalidCharsEscapingType
    ).strip()

    return canonize_type_name(type_str)


def reshare_from_ninja_type(
    type_obj: Type, type_name: None | str = None
) -> ReshDataType:
    type_name = (
        canonize_type_name(type_name)
        if type_name is not None
        else get_type_name(type_obj)
    )

    if " " in type_name or "(" in type_name:
        print("=" * 16)
        get_type_name(type_obj)
        print("=" * 16)
        raise ReshNinjaException(f"Invalid name detected! '{type_name}'")

    if type_name in RESH_TYPE_CACHE:
        logger.debug(f"Returning '{type_name}' from cache")
        return RESH_TYPE_CACHE[type_name]
    # if not isinstance(type_name, str):
    #    raise ReshNinjaException(f"Invalid type name type! '{type_name}'")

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
        logger.warning(f"Skipping vararg type '{type_name}'")
        return None
    elif tc == TypeClass.ValueTypeClass:
        logger.warning(f"Unhandled ValueTypeClass '{type_name}'")
    elif tc == TypeClass.NamedTypeReferenceClass:
        assert type_name is not None
        # TODO we somehow end up with infinite recursion here...
        # TODO implement type aliases to avoid duplicate types
        logger.debug(f"Creating type reference '{type_name}'")
        typeref_obj: NamedTypeReferenceType = cast(NamedTypeReferenceType, type_obj)
        target_type = typeref_obj.target(bv)
        if target_type is not None:
            resh_ref_type = reshare_from_ninja_type(target_type, type_name)
            if type_name != get_type_name(target_type):
                RESH_TYPE_CACHE[type_name] = resh_ref_type
            return resh_ref_type
        else:
            logger.warning(f"Can't find target type for type reference {type_name}")
    elif tc == TypeClass.WideCharTypeClass:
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
        # Binary Ninja API doesn't allow matching function type object created here and ones
        # created/looked up during symbol loading
        # Function signatures are handled during symbol loading

        found = False
        if type_name is not None:
            # Type is named, probably because it's references from a struct
            func_obj: FunctionType = cast(FunctionType, type_obj)
            content = get_function_type_content(func_obj)
            found = True
        # Binary Ninja maintains handles to type objects
        # We can use these to check identity (`Type.__eq__`)
        # but can't use it as a global identifier as it will change across runs
        if type_obj in RESH_FUNC_SYM_CACHE:
            return RESH_FUNC_SYM_CACHE[type_obj]
        # To get here the function signature:
        # - is not associated with a defined function
        # - is not named when referenced from a structure/pointer
        # - ???
        if not found:
            # print(repr(RESH_FUNC_SYM_CACHE.keys()))
            raise ReshNinjaException(
                f"Function signature not associated to symbol! {repr(type_obj)}"
            )
    elif tc == TypeClass.PointerTypeClass:
        logger.debug(f"Creating pointer '{type_name}'")
        pointer_obj: PointerType = cast(PointerType, type_obj)
        target_name: str = "dummy"
        try:
            target_name = str(pointer_obj.target.name)
        except NotImplementedError:
            assert type_name is not None
            target_name = (
                type_name + "_T"
            )  # We mark the target type as we don't know if the pointer type is appropriately marked with *'s
            # type_name+="*"
            # ret.name=type_name

        RESH_TYPE_CACHE[type_name] = ret  # type: ignore
        target_type = reshare_from_ninja_type(pointer_obj.target, target_name)
        content = ReshDataTypeContentPointerPy(target_type=target_type.name)
    else:
        logger.warning(f"Unknown type class {tc} for '{type_name}'")

    ret.content = content
    if type_name is None:
        raise ReshNinjaException(f"Type name is None! {type_obj}")
    RESH_TYPE_CACHE[type_name] = ret
    return ret


def get_function_type_content(func_obj: FunctionType) -> ReshDataTypeContentFunction:
    resh_ret_type = reshare_from_ninja_type(func_obj.return_value)
    arguments = []
    for arg in func_obj.parameters:
        resh_arg_type = reshare_from_ninja_type(arg.type)
        resh_arg = ReshFunctionArgumentPy(type=resh_arg_type.name, name=arg.name)
        arguments.append(resh_arg)
    content = ReshDataTypeContentFunctionPy(
        return_type=resh_ret_type.name, arguments=arguments
    )
    return content


def export_all_types(bv):
    # The type container holds every type defined for this database
    container = bv.type_container

    # Sorted output for readability
    for name in sorted(container.types.keys(), key=str):
        type_name, type_obj = container.types[name]
        # Skip if somehow absent
        if type_name is None or len(type_name) == 0:
            logger.warning(f"No type name for {type_obj}")
        if type_obj is None:
            logger.warning("Type object is None!")
            continue
        resh_type = reshare_from_ninja_type(type_obj, str(type_name))
        logger.info(f"Processed {resh_type.name}")


def address_to_resh(offset: int) -> ReshAddress:
    return ReshAddress(
        list(offset.to_bytes(8, byteorder="little", signed=False)),
        "ram",
    )


def export_all_symbols(bv: BinaryView) -> list[ReshSymbol]:
    all_symbols = []
    for sym_key, sym_list in bv.symbols.items():
        for sym in sym_list:
            if sym.type == SymbolType.FunctionSymbol:
                # Skipping Function symbols, will deal with those later
                continue
            logger.debug(f"Symbol Type: {sym.type} address: {sym.address:X}")
            resh_data_type = None
            if (
                sym.address in bv.data_vars
                and bv.data_vars[sym.address].type is not None
            ):
                logger.debug(
                    f"  symbols data_vary type: {bv.data_vars[sym.address].type}"
                )
                sym_data_type = bv.data_vars[sym.address].type
                type_name = None
                try:
                    type_name = str(sym_data_type.name)
                except NotImplementedError:
                    pass

                if type_name is None or len(type_name) == 0:
                    type_name = f"resh_sym_{sym.name}"

                logger.debug(f"Symbol data type name: '{type_name}'")
                resh_data_type = reshare_from_ninja_type(sym_data_type, type_name)
                RESH_FUNC_SYM_CACHE[sym_data_type] = resh_data_type
                RESH_TYPE_CACHE[type_name] = resh_data_type
            resh_sym = ReshSymbolPy(
                address=address_to_resh(sym.address),
                name=sym.name,
                type=resh_data_type.name if resh_data_type is not None else None,
            )

            all_symbols.append(resh_sym)
    for func in bv.functions:
        demangle_result = demangle_generic(bv.platform, func.name, bv)
        func_name = func.name
        if demangle_result is not None:
            func_name = demangle_result[1][0]
            # TODO use demangled type?
        try:
            resh_signature_content = get_function_type_content(func.type)
        except KeyError:  # Binary Ninja bug
            # File ".../python/binaryninja/types.py", line 1927, in create
            #    return Types[type_class](handle, platform, confidence)
            #           ~~~~~^^^^^^^^^^^^
            # KeyError: <TypeClass.ValueTypeClass: 10>
            logger.debug(f"Caught Binary Ninja bug, skipping {func.name}")
            # raise
            continue
        resh_signature_name = f"resh_func_{func_name}"
        resh_signature_type = ReshDataTypePy(
            name=resh_signature_name,
            size=func.type.width,
            content=resh_signature_content,
        )
        resh_sym = ReshSymbolPy(
            address=address_to_resh(func.start),
            name=func_name,
            type=resh_signature_type.name,
        )
        all_symbols.append(resh_sym)
        RESH_FUNC_SYM_CACHE[resh_signature_name] = func.type
        RESH_TYPE_CACHE[resh_signature_name] = resh_signature_type
    return all_symbols


def main(bv: BinaryView):
    export = ResharePy(
        project_name=os.path.basename(bv.file.filename),
    )

    # We MUST export symbols first so we can associate names to function types
    export.symbols.extend(export_all_symbols(bv))

    export_all_types(bv)
    export.data_types.extend([v for _, v in RESH_TYPE_CACHE.items()])

    with open(EXPORT_PATH, "w") as out:
        out.write(json.dumps(export.to_json_data(), indent=2))

    logger.info(f"{EXPORT_PATH} written")


# When run inside the Binary Ninja console `bv` is pre-defined
if __name__ == "__main__":
    main(bv)
