
"""
target_codegen.py
============================================================
PL/0 目标代码生成器（基于四元式）
支持嵌套过程的变量收集和CALL指令生成
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Dict, Tuple, Optional, Any, Union
from enum import Enum
from semantic_quad_codegen_onepass import Quad


# ============================================================
# 虚拟机指令集
# ============================================================

class OpCode(Enum):
    LIT = "LIT"  # 加载常量 LIT 0, a
    OPR = "OPR"  # 运算操作 OPR 0, a
    LOD = "LOD"  # 加载变量 LOD L, a
    STO = "STO"  # 存储变量 STO L, a
    CAL = "CAL"  # 调用过程 CAL L, a
    INT = "INT"  # 分配空间 INT 0, a
    JMP = "JMP"  # 无条件跳转 JMP 0, a
    JPC = "JPC"  # 条件跳转 JPC 0, a
    RED = "RED"  # 读整数 RED L, a
    WRT = "WRT"  # 写整数 WRT 0, 0
    HLT = "HLT"  # 停机


class OprCode(Enum):
    RET = 0  # 返回
    NEG = 1  # 取负
    ADD = 2  # 加法
    SUB = 3  # 减法
    MUL = 4  # 乘法
    DIV = 5  # 除法
    ODD = 6  # 奇偶判断
    MOD = 7  # 取模
    EQL = 8  # 等于
    NEQ = 9  # 不等于
    LSS = 10  # 小于
    GEQ = 11  # 大于等于
    GTR = 12  # 大于
    LEQ = 13  # 小于等于


@dataclass
class Instruction:
    opcode: OpCode
    L: int = 0
    A: Any = None
    comment: str = ""

    def __str__(self) -> str:
        cmt = f"  ; {self.comment}" if self.comment else ""
        if self.A is not None:
            return f"{self.opcode.value:3s} {self.L:1d}, {self.A:4d}{cmt}"
        else:
            return f"{self.opcode.value:3s} {self.L:1d},     {cmt}"


# ============================================================
# 目标代码生成器
# ============================================================

class TargetCodeGenerator:
    def __init__(self, quads: List[Quad], symtab: Any):
        self.quads = quads
        self.symtab = symtab
        self.code: List[Instruction] = []

        # 变量地址映射：name@Llevel -> (level, addr)
        self.var_addresses: Dict[str, Tuple[int, int]] = {}

        # 跳转标签映射
        self.quad_to_instr: Dict[int, int] = {}  # quad index -> instruction index

        # 过程入口点映射：proc_name -> instruction address
        self.proc_entries: Dict[str, int] = {}

        # 过程层级映射：proc_name -> level
        self.proc_levels: Dict[str, int] = {}

        # 变量计数器：level -> count
        self.var_count_by_level: Dict[int, int] = {}

    def generate(self) -> List[Instruction]:
        """生成目标代码"""
        print("开始生成目标代码...")

        # 1. 分析四元式，收集所有过程信息
        self.analyze_procedures()

        # 2. 收集所有层级的变量地址信息
        self.collect_all_variable_addresses()

        # 3. 建立跳转映射
        self.build_jump_mapping()

        # 4. 生成主程序入口
        self.generate_program_entry()

        # 5. 初始化参数栈
        self.param_stack = []

        # 5. 翻译四元式
        self.translate_all_quads()

        # 6. 生成主过程调用（放在代码末尾）
        #self.generate_main_procedure_call()

        # 7. 添加停机指令
        # 检查最后一条指令是不是HLT
        if not self.code or self.code[-1].opcode != OpCode.HLT:
            self.code.append(Instruction(OpCode.HLT, comment="程序结束"))

        print(f"目标代码生成完成，共 {len(self.code)} 条指令")
        return self.code

    def analyze_procedures(self) -> None:
        """分析四元式，收集过程信息（修复嵌套过程层级计算）"""
        print("\n分析过程信息:")

        # 用于跟踪过程嵌套的栈
        proc_stack = []  # 存储过程名
        level_map = {}  # 过程名 -> 层级

        for i, quad in enumerate(self.quads):
            if quad.op == "PROC_BEGIN":
                proc_name = quad.arg1
                # 计算当前过程的层级
                if not proc_stack:
                    # 第一个过程，层级为0
                    level = 0
                else:
                    # 嵌套过程，层级加1
                    level = level_map[proc_stack[-1]] + 1

                level_map[proc_name] = level
                self.proc_levels[proc_name] = level
                self.proc_entries[proc_name] = len(self.code)  # 先占位，后面会修正

                proc_stack.append(proc_name)
                print(f"  过程 {proc_name}: 层级={level}")

            elif quad.op == "PROC_END":
                if proc_stack:
                    proc_stack.pop()

    def get_procedure_level(self, proc_name: str) -> int:
        """从符号表或已分析信息中获取过程的层级"""
        # 首先从已分析的信息中获取
        if proc_name in self.proc_levels:
            return self.proc_levels[proc_name]

        # 尝试从符号表获取
        if hasattr(self.symtab, 'scopes') and self.symtab.scopes:
            # 搜索所有作用域
            for scope in self.symtab.scopes:
                if proc_name in scope:
                    entry = scope[proc_name]
                    if hasattr(entry, 'level'):
                        return entry.level

        # 默认返回0
        return 0

    def collect_all_variable_addresses(self) -> None:
        """收集所有层级的变量地址信息（排除过程名）"""
        print("\n收集所有层级变量地址信息:")

        # 先显示过程层级信息
        print("  过程层级信息:")
        for proc_name, level in self.proc_levels.items():
            print(f"    {proc_name}: 层级={level}")

        # 首先从四元式中提取所有变量信息
        all_vars = self.extract_all_vars_from_quads()

        # 获取所有过程名
        proc_names = set(self.proc_entries.keys())

        # 为每个层级的变量分配地址（排除过程名）
        for level in sorted(all_vars.keys()):
            level_vars = all_vars[level]

            # 移除过程名
            real_vars = []
            for var in level_vars:
                # 提取变量名（去掉层级信息）
                var_name = var.split("@")[0] if "@" in var else var
                if var_name not in proc_names:
                    real_vars.append(var)

            if real_vars:
                print(f"  层级 {level} 的变量: {sorted(real_vars)}")

                # 分配地址：从3开始（跳过活动记录头）
                base_addr = 3
                for i, var_name in enumerate(sorted(real_vars)):
                    addr = base_addr + i
                    self.var_addresses[var_name] = (level, addr)
                    print(f"    {var_name} -> 地址 {addr}")

    def extract_all_vars_from_quads(self) -> Dict[int, set]:
        """从四元式中提取所有层级的变量（排除过程名）"""
        vars_by_level: Dict[int, set] = {}

        # 获取所有过程名
        proc_names = set(self.proc_entries.keys())

        for quad in self.quads:
            # 收集所有参数中的变量
            for arg in [quad.arg1, quad.arg2, quad.res]:
                if isinstance(arg, str):
                    # 解析变量名和层级
                    var_name, level = self.parse_var_name_with_level(arg)
                    if var_name and var_name not in proc_names:
                        # 构建标准变量名
                        std_var_name = f"{var_name}@L{level}"
                        if level not in vars_by_level:
                            vars_by_level[level] = set()
                        vars_by_level[level].add(std_var_name)

        return vars_by_level

    def parse_var_name_with_level(self, var_str: str) -> Tuple[str, int]:
        """解析带层级的变量名，如 sum@L1 -> (sum, 1)"""
        if not isinstance(var_str, str):
            return None, 0

        # 分离变量名和层级
        if "@L" in var_str:
            parts = var_str.split("@L")
            if len(parts) == 2:
                var_name = parts[0]
                try:
                    level = int(parts[1])
                    return var_name, level
                except ValueError:
                    pass

        # 如果没有层级信息，默认为层级0
        return var_str, 0

    def is_variable_symbol(self, entry) -> bool:
        """判断符号是否为变量（不是过程）"""
        # 方法1：通过kind属性判断
        if hasattr(entry, 'kind'):
            kind = entry.kind
            kind_value = getattr(kind, 'value', kind)

            # 根据你的SymbolKind枚举来判断
            if isinstance(kind_value, int):
                # VAR类型
                return kind_value == 3
            elif isinstance(kind_value, str):
                # 字符串形式的kind
                return kind_value.lower() in ['var', 'variable']

        # 方法2：通过其他属性判断
        if hasattr(entry, 'is_procedure'):
            return not entry.is_procedure

        if hasattr(entry, 'is_variable'):
            return entry.is_variable

        # 方法3：通过地址判断（如果地址是0，可能是程序名）
        if hasattr(entry, 'addr'):
            return entry.addr != 0

        return True  # 默认认为是变量

    def build_jump_mapping(self) -> None:
        """建立四元式索引到指令索引的映射"""
        print("\n建立跳转映射:")

        self.quad_to_instr.clear()
        # 先模拟执行一遍生成代码，得到精确的指令位置映射
        # 使用一个临时的列表来模拟指令生成
        current_instr = 0

        # 第一步：计算初始指令位置（程序入口）
        # INT指令
        current_instr += 1

        # 每个变量的初始化（2条指令）
        # 只初始化层级0的变量（全局变量）
        # 过滤出层级0的真实变量（排除过程名）
        proc_names = set(self.proc_entries.keys())
        level0_vars = []
        for var_name in self.var_addresses:
            if "@L0" in var_name:
                # 提取变量名（去掉层级信息）
                base_name = var_name.split("@")[0]
                if base_name not in proc_names:
                    level0_vars.append(var_name)

        num_vars = len(level0_vars)
        current_instr += num_vars * 2

        # 主过程标签
        current_instr += 1

        # 遍历所有四元式，精确计算每个四元式对应的第一条指令位置
        i = 0
        while i < len(self.quads):
            quad = self.quads[i]

            if quad.op == "REMOVED":
                i += 1
                continue

            # 记录当前四元式的指令位置
            self.quad_to_instr[i] = current_instr - 1
            print(f"  四元式 {i}: {quad.op} -> 指令 {current_instr}")

            # 计算这个四元式会生成多少条指令
            instr_count = self.calculate_instruction_count(quad, i)
            current_instr += instr_count

            # 如果是条件跳转+JMP组合，跳过下一个四元式
            if quad.op in ["J<", "J<=", "J>", "J>=", "J=", "J<>", "JODD"]:
                next_quad = self.quads[i + 1] if i + 1 < len(self.quads) else None
                if next_quad and next_quad.op == "JMP":
                    # 为JMP也记录位置（它使用相同的第一条指令位置）
                    self.quad_to_instr[i + 1] = self.quad_to_instr[i]
                    i += 1  # 跳过JMP

            i += 1

    def calculate_instruction_count(self, quad: Quad, idx: int) -> int:
        """计算一个四元式会生成多少条指令"""
        if quad.op == "PROC_BEGIN":
            return 1  # 过程开始标签
        elif quad.op == "PROC_END":
            return 1  # RET指令
        elif quad.op == ":=":
            return 2  # 赋值：加载 + 存储
        elif quad.op in ["+", "-", "*", "/"]:
            return 4  # 算术运算：加载2个操作数 + OPR + 存储结果
        elif quad.op == "JMP":
            return 1  # 无条件跳转
        elif quad.op in ["J<", "J<=", "J>", "J>=", "J=", "J<>", "JODD"]:
            # 检查下一个四元式是否是JMP
            next_quad = self.quads[idx + 1] if idx + 1 < len(self.quads) else None
            if next_quad and next_quad.op == "JMP":
                return 5  # 条件跳转+JMP组合
            else:
                return 4  # 单独的条件跳转
        elif quad.op == "WRITE":
            return 2  # 写：加载 + WRT
        elif quad.op == "READ":
            return 1  # 读：RED
        elif quad.op == "CALL":
            return 1  # 调用：CAL指令
        else:
            return 1

    def generate_program_entry(self) -> None:
        """生成程序入口代码"""
        print("\n生成程序入口:")

        # 只初始化层级0的真实变量（排除过程名）
        # 获取所有过程名
        proc_names = set(self.proc_entries.keys())

        # 过滤出层级0的变量，并排除过程名
        level0_vars = []
        for var_name in self.var_addresses:
            if "@L0" in var_name:
                # 提取变量名（去掉层级信息）
                base_name = var_name.split("@")[0]
                if base_name not in proc_names:
                    level0_vars.append(var_name)

        num_globals = len(level0_vars)

        # PL/0标准栈空间：活动记录头(3) + 全局变量 + 临时空间(3)
        stack_size = 3 + num_globals + 3

        print(f"  分配栈空间: {stack_size} 个单元")
        print(f"  全局变量数量: {num_globals}")
        if num_globals > 0:
            print(f"  全局变量列表: {level0_vars}")

        # INT指令分配栈空间
        self.code.append(Instruction(OpCode.INT, 0, stack_size,
                                     comment="分配栈空间"))

        # 初始化全局变量（将全局变量初始化为0）
        for var_name in level0_vars:  # 修复：这里需要遍历变量列表
            level, addr = self.var_addresses[var_name]
            self.code.append(Instruction(OpCode.LIT, 0, 0,
                                         comment=f"初始化 {var_name}"))
            self.code.append(Instruction(OpCode.STO, level, addr,
                                         comment=f"存储到 {var_name}"))

    def generate_main_procedure_call(self) -> None:
        """生成主过程调用"""
        print("\n生成主过程调用:")

        # 查找主过程入口地址
        main_proc_name = None
        for name in self.proc_entries:
            if name.lower() in ["compare", "main", "simple"]:
                main_proc_name = name
                break

        # 如果没有找到，使用第一个过程
        if main_proc_name is None and self.proc_entries:
            main_proc_name = list(self.proc_entries.keys())[0]

        if main_proc_name in self.proc_entries:
            main_proc_addr = self.proc_entries[main_proc_name]
            print(f"  调用主过程 {main_proc_name} (地址: {main_proc_addr})")

            # 直接跳转到主过程，而不是调用
            # 因为主程序就是顶层，不需要通过CAL调用
            self.code.append(Instruction(OpCode.JMP, 0, main_proc_addr,
                                         comment=f"跳转到主过程 {main_proc_name}"))
        else:
            print("  警告: 未找到主过程")

    def translate_all_quads(self) -> None:  # 修复：移出generate_main_procedure_call方法
        """翻译所有四元式"""
        print("\n翻译四元式:")

        i = 0
        while i < len(self.quads):
            quad = self.quads[i]

            if quad.op == "REMOVED":
                i += 1
                continue

            print(f"  翻译四元式 {i}: {quad.op} {quad.arg1} {quad.arg2} {quad.res}")

            # 更新过程入口地址（PROC_BEGIN时）
            if quad.op == "PROC_BEGIN":
                proc_name = quad.arg1
                self.proc_entries[proc_name] = len(self.code)
                self.code.append(Instruction(OpCode.LIT, 0, 0,
                                             comment=f"过程 {proc_name} 开始"))
                i += 1
                continue

            # 特殊处理：条件跳转+JMP组合
            if quad.op in ["J<", "J<=", "J>", "J>=", "J=", "J<>", "JODD"]:
                # 检查下一个四元式是否是JMP
                next_quad = self.quads[i + 1] if i + 1 < len(self.quads) else None
                if next_quad and next_quad.op == "JMP":
                    self.translate_conditional_with_jump(quad, next_quad)
                    i += 2  # 跳过两个四元式
                    continue

            # 处理其他四元式类型
            handler_map = {
                "PROC_END": self.translate_proc_end,
                ":=": self.translate_assignment,
                "+": self.translate_arithmetic,
                "-": self.translate_arithmetic,
                "*": self.translate_arithmetic,
                "/": self.translate_arithmetic,
                "JMP": self.translate_jump,
                "J<": self.translate_simple_conditional_jump,
                "J<=": self.translate_simple_conditional_jump,
                "J>": self.translate_simple_conditional_jump,
                "J>=": self.translate_simple_conditional_jump,
                "J=": self.translate_simple_conditional_jump,
                "J<>": self.translate_simple_conditional_jump,
                "JODD": self.translate_simple_conditional_jump,
                "WRITE": self.translate_write,
                "READ": self.translate_read,
                "CALL": self.translate_call,
                "PARAM": self.translate_param,
            }

            handler = handler_map.get(quad.op)
            if handler:
                handler(quad)
            else:
                print(f"    警告: 未知四元式操作 {quad.op}")

            i += 1

    def translate_call(self, quad: Quad) -> None:
        """翻译过程调用 CALL"""
        proc_name = quad.arg1  # 过程名
        param_count = quad.arg2  # 参数个数

        if proc_name in self.proc_entries:
            proc_addr = self.proc_entries[proc_name]

            # 获取过程层级
            called_level = self.proc_levels.get(proc_name, 0)

            # 获取调用点的层级
            calling_level = self.get_calling_level(quad)

            print(f"    调用过程 {proc_name}:")
            print(f"      目标地址={proc_addr}, 参数个数={param_count}")
            print(f"      被调用层级={called_level}, 调用层级={calling_level}")

            # 检查参数栈
            actual_param_count = 0
            if hasattr(self, 'param_stack'):
                actual_param_count = len(self.param_stack)
                print(f"      实际已传递的参数: {actual_param_count} 个")

                # 显示参数详情
                for i, param in enumerate(self.param_stack):
                    print(f"        参数{param['index']}: {param['value']}")

                # 清空参数栈
                self.param_stack.clear()

            # 生成CAL指令
            # CAL指令的L参数是层级差（被调用者层级 - 调用者层级）
            L = called_level - calling_level

            self.code.append(Instruction(OpCode.CAL, L, proc_addr,
                                         comment=f"调用过程 {proc_name} (参数={param_count})"))
        else:
            print(f"    错误: 未找到过程 {proc_name} 的入口地址")

    def get_calling_level(self, quad: Quad) -> int:
        """获取调用点的层级"""
        # 从四元式中的变量推断当前层级
        # 检查四元式中的所有参数

        # 方法1：从参数中推断
        for arg in [quad.arg1, quad.arg2, quad.res]:
            if isinstance(arg, str) and "@L" in arg:
                parts = arg.split("@L")
                if len(parts) == 2:
                    try:
                        return int(parts[1])
                    except ValueError:
                        pass

        # 方法2：从当前处理的变量推断
        # 查找最近访问的变量的层级
        for var_name in self.var_addresses.keys():
            if "@L" in var_name:
                parts = var_name.split("@L")
                if len(parts) == 2:
                    try:
                        return int(parts[1])
                    except ValueError:
                        pass

        # 方法3：默认为0（全局层级）
        return 0

    def translate_param(self, quad: Quad) -> None:
        """
        翻译参数传递四元式
        格式: PARAM arg_value param_index None
        - arg_value: 参数值（如 x@L0）
        - param_index: 参数索引
        - res: None
        """
        arg_value = quad.arg1  # 如 "x@L0"
        param_index = quad.arg2  # 如 0, 1, 2...

        print(f"    参数传递: 参数{param_index} = {arg_value}")

        # 检查arg_value的类型
        if isinstance(arg_value, (int, float)):
            # 常数参数
            const_value = int(arg_value)
            self.code.append(Instruction(OpCode.LIT, 0, const_value,
                                         comment=f"传递常数参数{param_index}: {const_value}"))
            print(f"      加载常数 {const_value} 作为参数{param_index}")

        elif isinstance(arg_value, str):
            # 变量参数
            # 解析变量名和层级
            if "@L" in arg_value:
                # 变量带有层级信息，如 "x@L0"
                parts = arg_value.split("@L")
                if len(parts) == 2:
                    var_name = parts[0]
                    try:
                        level = int(parts[1])

                        # 构造标准变量名
                        std_var_name = f"{var_name}@L{level}"

                        # 获取变量地址
                        if std_var_name in self.var_addresses:
                            var_level, var_offset = self.var_addresses[std_var_name]

                            # 加载变量值到栈顶
                            self.code.append(Instruction(OpCode.LOD, var_level, var_offset,
                                                         comment=f"传递参数{param_index}: {arg_value}"))
                            print(f"      从({var_level},{var_offset})加载{arg_value}作为参数{param_index}")
                        else:
                            # 变量未找到，可能是常数或需要特殊处理
                            try:
                                # 尝试解析为常数
                                const_value = int(var_name)
                                self.code.append(Instruction(OpCode.LIT, 0, const_value,
                                                             comment=f"传递常数参数{param_index}: {const_value}"))
                                print(f"      加载常数 {const_value} 作为参数{param_index}")
                            except ValueError:
                                print(f"      错误: 未找到变量 {arg_value} 的地址")

                    except ValueError:
                        print(f"      警告: 无法解析变量层级 {arg_value}")
            else:
                # 变量没有层级信息
                # 尝试查找变量地址
                addr = self.get_var_address(arg_value)
                if addr:
                    level, offset = addr
                    self.code.append(Instruction(OpCode.LOD, level, offset,
                                                 comment=f"传递参数{param_index}: {arg_value}"))
                    print(f"      从({level},{offset})加载{arg_value}作为参数{param_index}")
                else:
                    print(f"      警告: 未找到变量 {arg_value} 的地址")
        else:
            print(f"      警告: 未知参数类型 {type(arg_value)}")

        # 记录参数传递信息
        if not hasattr(self, 'param_stack'):
            self.param_stack = []

        self.param_stack.append({
            'index': param_index,
            'value': arg_value
        })

    def translate_proc_end(self, quad: Quad) -> None:
        """翻译过程结束"""
        proc_name = quad.arg1 if quad.arg1 else "unknown"

        # 判断是否为顶级主程序
        # 顶级主程序的层级为0
        proc_level = self.proc_levels.get(proc_name, 0)

        if proc_level == 0 and proc_name.lower() in ["compare", "main", "simple"]:
            # 顶级主程序结束，用HLT指令
            self.code.append(Instruction(OpCode.HLT, comment=f"程序 {proc_name} 结束"))
        else:
            # 嵌套过程结束，用RET指令返回调用者
            self.code.append(Instruction(OpCode.OPR, 0, OprCode.RET.value,
                                         comment=f"过程 {proc_name} 结束"))

    def translate_conditional_with_jump(self, cond_quad: Quad, jump_quad: Quad) -> None:
        """翻译条件跳转+紧接着的JMP"""
        print(f"    翻译条件跳转+JMP组合: {cond_quad.op} + {jump_quad.op}")

        # 加载第一个操作数
        if isinstance(cond_quad.arg1, (int, float)):
            # 常数操作数
            self.code.append(Instruction(OpCode.LIT, 0, int(cond_quad.arg1),
                                         comment=f"加载常数 {cond_quad.arg1}"))
        elif isinstance(cond_quad.arg1, str) and cond_quad.arg1 != "None":
            # 变量操作数
            addr = self.get_var_address(cond_quad.arg1)
            if addr:
                level, offset = addr
                self.code.append(Instruction(OpCode.LOD, level, offset,
                                             comment=f"加载 {cond_quad.arg1}"))

        # 加载第二个操作数（如果有）
        if cond_quad.op != "JODD":  # JODD只需要一个操作数
            if isinstance(cond_quad.arg2, (int, float)):
                # 常数操作数
                self.code.append(Instruction(OpCode.LIT, 0, int(cond_quad.arg2),
                                             comment=f"加载常数 {cond_quad.arg2}"))
            elif isinstance(cond_quad.arg2, str) and cond_quad.arg2 != "None":
                # 变量操作数
                addr = self.get_var_address(cond_quad.arg2)
                if addr:
                    level, offset = addr
                    self.code.append(Instruction(OpCode.LOD, level, offset,
                                                 comment=f"加载 {cond_quad.arg2}"))

        # 执行比较运算
        compare_map = {
            "JODD": OprCode.ODD.value,
            "J<": OprCode.LSS.value,
            "J<=": OprCode.LEQ.value,
            "J>": OprCode.GTR.value,
            "J>=": OprCode.GEQ.value,
            "J=": OprCode.EQL.value,
            "J<>": OprCode.NEQ.value,
        }

        if cond_quad.op in compare_map:
            opr_code = compare_map[cond_quad.op]
            self.code.append(Instruction(OpCode.OPR, 0, opr_code,
                                         comment=f"{cond_quad.op} 比较"))

        # 条件为真时跳转到cond_quad.res
        self.generate_jump(cond_quad.res, OpCode.JPC,
                           f"如果条件为真，跳转到四元式 {cond_quad.res}")

        # 条件为假时跳转到jump_quad.res
        self.generate_jump(jump_quad.res, OpCode.JMP,
                           f"否则跳转到四元式 {jump_quad.res}")

    def translate_simple_conditional_jump(self, quad: Quad) -> None:
        """翻译简单的条件跳转（没有紧随的JMP）"""
        print(f"    翻译简单条件跳转: {quad.op}")

        # 加载第一个操作数
        if isinstance(quad.arg1, (int, float)):
            # 常数操作数
            self.code.append(Instruction(OpCode.LIT, 0, int(quad.arg1),
                                         comment=f"加载常数 {quad.arg1}"))
        elif isinstance(quad.arg1, str) and quad.arg1 != "None":
            # 变量操作数
            addr = self.get_var_address(quad.arg1)
            if addr:
                level, offset = addr
                self.code.append(Instruction(OpCode.LOD, level, offset,
                                             comment=f"加载 {quad.arg1}"))

        # 加载第二个操作数（如果有）
        if quad.op != "JODD":  # JODD只需要一个操作数
            if isinstance(quad.arg2, (int, float)):
                # 常数操作数
                self.code.append(Instruction(OpCode.LIT, 0, int(quad.arg2),
                                             comment=f"加载常数 {quad.arg2}"))
            elif isinstance(quad.arg2, str) and quad.arg2 != "None":
                # 变量操作数
                addr = self.get_var_address(quad.arg2)
                if addr:
                    level, offset = addr
                    self.code.append(Instruction(OpCode.LOD, level, offset,
                                                 comment=f"加载 {quad.arg2}"))

        # 执行比较
        compare_map = {
            "JODD": OprCode.ODD.value,
            "J<": OprCode.LSS.value,
            "J<=": OprCode.LEQ.value,
            "J>": OprCode.GTR.value,
            "J>=": OprCode.GEQ.value,
            "J=": OprCode.EQL.value,
            "J<>": OprCode.NEQ.value,
        }

        if quad.op in compare_map:
            opr_code = compare_map[quad.op]
            self.code.append(Instruction(OpCode.OPR, 0, opr_code,
                                         comment=f"{quad.op} 比较"))

        # 条件为假时跳转
        self.generate_jump(quad.res, OpCode.JPC,
                           f"如果条件为假，跳转到 {quad.res}")

    def load_operand(self, operand, comment: str) -> None:
        """加载操作数到栈顶"""
        if isinstance(operand, (int, float)):
            self.code.append(Instruction(OpCode.LIT, 0, int(operand),
                                         comment=f"加载常数 {operand}"))
        elif isinstance(operand, str) and operand != "None":
            addr = self.get_var_address(operand)
            if addr:
                level, offset = addr
                self.code.append(Instruction(OpCode.LOD, level, offset,
                                             comment=comment))

    def generate_jump(self, target_quad: Any, jump_op: OpCode, comment: str) -> None:
        """生成跳转指令"""
        if isinstance(target_quad, int):
            if target_quad in self.quad_to_instr:
                target_instr = self.quad_to_instr[target_quad]
                self.code.append(Instruction(jump_op, 0, target_instr,
                                             comment=f"{comment}"))
                print(f"      跳转到: 四元式 {target_quad} -> 指令 {target_instr}")
            else:
                print(f"      错误: 跳转目标四元式 {target_quad} 未找到")

    def get_var_address(self, var_str: str) -> Tuple[int, int]:
        """获取变量的地址（层级，偏移）"""
        if not isinstance(var_str, str):
            return None

        # 检查变量名是否已包含层级信息
        if "@L" in var_str:
            # 直接查找
            if var_str in self.var_addresses:
                return self.var_addresses[var_str]

            # 尝试解析变量名
            var_name, level = self.parse_var_name_with_level(var_str)
            if var_name:
                # 构造标准格式的变量名
                std_var_name = f"{var_name}@L{level}"
                if std_var_name in self.var_addresses:
                    return self.var_addresses[std_var_name]

        # 临时变量处理
        if var_str.startswith('t'):
            if var_str not in self.var_addresses:
                # 分配临时变量地址（从层级0的地址池分配）
                level = 0
                # 计算下一个可用地址
                max_addr = 3  # 从3开始
                for addr_info in self.var_addresses.values():
                    lvl, addr = addr_info
                    if lvl == level and addr >= max_addr:
                        max_addr = addr + 1

                self.var_addresses[var_str] = (level, max_addr)
                print(f"    分配临时变量 {var_str} -> 地址 {max_addr}")

            return self.var_addresses[var_str]

        print(f"    警告: 变量 {var_str} 未找到地址映射")
        return (0, 3)  # 返回默认地址避免崩溃

    def translate_assignment(self, quad: Quad) -> None:
        """翻译赋值语句 :="""
        # 加载源值
        if isinstance(quad.arg1, (int, float)):
            self.code.append(Instruction(OpCode.LIT, 0, int(quad.arg1),
                                         comment=f"加载常量 {quad.arg1}"))
        elif isinstance(quad.arg1, str) and quad.arg1 != "None":
            addr = self.get_var_address(quad.arg1)
            if addr:
                level, offset = addr
                self.code.append(Instruction(OpCode.LOD, level, offset,
                                             comment=f"加载 {quad.arg1}"))

        # 存储到目标
        if isinstance(quad.res, str) and quad.res != "None":
            addr = self.get_var_address(quad.res)
            if addr:
                level, offset = addr
                self.code.append(Instruction(OpCode.STO, level, offset,
                                             comment=f"存储到 {quad.res}"))

    def translate_arithmetic(self, quad: Quad) -> None:
        """翻译算术运算 + - * /"""
        # 加载第一个操作数
        if isinstance(quad.arg1, (int, float)):
            self.code.append(Instruction(OpCode.LIT, 0, int(quad.arg1),
                                         comment=f"加载 {quad.arg1}"))
        elif isinstance(quad.arg1, str) and quad.arg1 != "None":
            addr = self.get_var_address(quad.arg1)
            if addr:
                level, offset = addr
                self.code.append(Instruction(OpCode.LOD, level, offset,
                                             comment=f"加载 {quad.arg1}"))

        # 加载第二个操作数
        if isinstance(quad.arg2, (int, float)):
            self.code.append(Instruction(OpCode.LIT, 0, int(quad.arg2),
                                         comment=f"加载 {quad.arg2}"))
        elif isinstance(quad.arg2, str) and quad.arg2 != "None":
            addr = self.get_var_address(quad.arg2)
            if addr:
                level, offset = addr
                self.code.append(Instruction(OpCode.LOD, level, offset,
                                             comment=f"加载 {quad.arg2}"))

        # 执行运算
        op_map = {
            "+": OprCode.ADD.value,
            "-": OprCode.SUB.value,
            "*": OprCode.MUL.value,
            "/": OprCode.DIV.value,
        }

        if quad.op in op_map:
            self.code.append(Instruction(OpCode.OPR, 0, op_map[quad.op],
                                         comment=f"{quad.op} 运算"))

        # 存储结果
        if isinstance(quad.res, str) and quad.res != "None":
            addr = self.get_var_address(quad.res)
            if addr:
                level, offset = addr
                self.code.append(Instruction(OpCode.STO, level, offset,
                                             comment=f"存储结果到 {quad.res}"))

    def translate_jump(self, quad: Quad) -> None:
        """翻译无条件跳转 JMP"""
        self.generate_jump(quad.res, OpCode.JMP, f"跳转到四元式 {quad.res}")

    def translate_write(self, quad: Quad) -> None:
        """翻译写语句 WRITE"""
        # 加载要输出的值
        if quad.arg1 is not None and quad.arg1 != "None":
            self.load_operand(quad.arg1, f"加载 {quad.arg1}")

        # 输出
        self.code.append(Instruction(OpCode.WRT, 0, 0, comment="输出"))

    def translate_read(self, quad: Quad) -> None:
        """翻译读语句 READ"""
        if isinstance(quad.res, str) and quad.res != "None":
            addr = self.get_var_address(quad.res)
            if addr:
                level, offset = addr
                self.code.append(Instruction(OpCode.RED, level, offset,
                                             comment=f"读取到 {quad.res}"))


# ============================================================
# 虚拟机（解释执行）
# ============================================================

class VirtualMachine:
    def __init__(self, code: List[Instruction], memory_size: int = 1000):
        self.code = code
        self.pc = 0

        # 数据栈
        self.S = [0] * memory_size
        self.T = 0  # 栈顶指针
        self.B = 0  # 基址指针

        self.running = True
        self.max_instructions = 500
        self.output = []

        # 找到HLT指令的位置
        self.hlt_address = self.find_hlt_address()

    def find_hlt_address(self) -> int:
        """找到HLT指令的地址"""
        for i, instr in enumerate(self.code):
            if instr.opcode == OpCode.HLT:
                return i
        return len(self.code) - 1

    def push(self, value: int):
        if self.T >= len(self.S):
            raise RuntimeError("栈溢出")
        self.S[self.T] = value
        self.T += 1

    def pop(self) -> int:
        if self.T <= 0:
            raise RuntimeError("栈下溢")
        self.T -= 1
        return self.S[self.T]

    def base(self, L: int) -> int:
        """通过静态链找到第L层的基址"""
        b = self.B
        while L > 0:
            if b < 0 or b >= len(self.S):
                return 0
            b = self.S[b]
            L -= 1
        return b

    def execute(self):
        print(f"开始执行目标代码，共 {len(self.code)} 条指令")
        print("=" * 60)

        instruction_count = 0

        while self.running and self.pc < len(self.code):
            if instruction_count >= self.max_instructions:
                print(f"\n警告: 达到最大指令限制 ({self.max_instructions})")
                break

            instr = self.code[self.pc]

            # 显示前50条指令的执行情况
            if instruction_count < 50:
                print(f"PC={self.pc:04d}: {instr}, T={self.T}, B={self.B}")

            instruction_count += 1
            self.pc += 1

            try:
                self.execute_instruction(instr)
            except Exception as e:
                print(f"\n执行错误 (PC={self.pc - 1}): {instr}")
                print(f"错误: {e}")
                break

        print(f"\n执行完成，共执行 {instruction_count} 条指令")
        if self.output:
            print(f"程序输出: {self.output}")

    def execute_instruction(self, instr: Instruction):
        op = instr.opcode

        if op == OpCode.LIT:
            self.push(instr.A)

        elif op == OpCode.LOD:
            addr = self.base(instr.L) + instr.A
            self.push(self.S[addr])

        elif op == OpCode.STO:
            value = self.pop()
            addr = self.base(instr.L) + instr.A
            self.S[addr] = value

        elif op == OpCode.OPR:
            if instr.A == OprCode.ADD.value:
                b = self.pop()
                a = self.pop()
                self.push(a + b)
            elif instr.A == OprCode.SUB.value:
                b = self.pop()
                a = self.pop()
                self.push(a - b)
            elif instr.A == OprCode.MUL.value:
                b = self.pop()
                a = self.pop()
                self.push(a * b)
            elif instr.A == OprCode.DIV.value:
                b = self.pop()
                a = self.pop()
                if b == 0:
                    raise RuntimeError("除零错误")
                self.push(a // b)
            elif instr.A == OprCode.EQL.value:
                b = self.pop()
                a = self.pop()
                self.push(1 if a == b else 0)
            elif instr.A == OprCode.NEQ.value:
                b = self.pop()
                a = self.pop()
                self.push(1 if a != b else 0)
            elif instr.A == OprCode.LSS.value:
                b = self.pop()
                a = self.pop()
                self.push(1 if a < b else 0)
            elif instr.A == OprCode.LEQ.value:
                b = self.pop()
                a = self.pop()
                self.push(1 if a <= b else 0)
            elif instr.A == OprCode.GTR.value:
                b = self.pop()
                a = self.pop()
                self.push(1 if a > b else 0)
            elif instr.A == OprCode.GEQ.value:
                b = self.pop()
                a = self.pop()
                self.push(1 if a >= b else 0)
            elif instr.A == OprCode.ODD.value:
                a = self.pop()
                self.push(1 if a % 2 == 1 else 0)
            elif instr.A == OprCode.RET.value:
                # 过程返回：修复返回地址处理

                # 保存返回值（如果有）
                return_value = None
                # 返回值在当前栈顶之下（如果有局部变量）
                if self.T > self.B + 3:
                    # 获取可能的返回值（栈顶）
                    return_value = self.pop()

                # 恢复调用前的栈顶位置（删除局部变量和活动记录）
                self.T = self.B

                # 恢复静态链（从活动记录中）
                static_link = self.S[self.B + 2]

                # 恢复动态链（旧基址）
                old_B = self.S[self.B]

                # 恢复返回地址
                return_pc = self.S[self.B + 1]

                # 恢复基址
                self.B = old_B

                # 如果有返回值，压回栈顶
                if return_value is not None:
                    self.push(return_value)

                # 设置程序计数器为返回地址
                self.pc = return_pc
                return  # 直接返回，不执行下面的self.pc递增

        elif op == OpCode.JMP:
            self.pc = instr.A
            return
        elif op == OpCode.JPC:
            condition = self.pop()
            if condition == 1:  # 条件为真时跳转
                self.pc = instr.A

        elif op == OpCode.INT:
            self.T += instr.A

        elif op == OpCode.RED:
            try:
                value = int(input("请输入整数: "))
                addr = self.base(instr.L) + instr.A
                self.S[addr] = value
            except ValueError:
                raise RuntimeError("输入必须是整数")

        elif op == OpCode.WRT:
            value = self.pop()
            self.output.append(value)
            print(f"输出: {value}")

        elif op == OpCode.HLT:
            self.running = False

        elif op == OpCode.CAL:
            # 调用过程：修复压栈顺序
            # 标准PL/0活动记录布局：
            # 动态链 | 返回地址 | 静态链 | 参数/局部变量...

            # 保存返回地址（CAL指令的下一条指令）
            return_addr = self.pc  # 注意：self.pc已经递增过1

            # 压入活动记录
            self.push(self.B)  # 动态链（旧基址）
            self.push(return_addr)  # 返回地址
            self.push(self.base(instr.L))  # 静态链

            # 设置新基址
            self.B = self.T - 3

            # 跳转到过程入口
            self.pc = instr.A
            return  # 直接返回，不执行下面的self.pc递增

        # 注意：只有在没有return语句的情况下，self.pc才会递增
        # 对于需要修改pc的指令（JMP, JPC, CAL, RET），我们使用return提前退出


# ============================================================
# 工具函数
# ============================================================

def format_instruction_listing(code: List[Instruction]) -> str:
    lines = []
    for i, instr in enumerate(code):
        lines.append(f"{i:04d}: {instr}")
    return "\n".join(lines)


def execute_target_code(code: List[Instruction]) -> List[int]:
    vm = VirtualMachine(code)
    vm.execute()
    return vm.output
