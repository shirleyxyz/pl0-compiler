from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from enum import Enum

# 优化模式枚举
class OptimizationMode(Enum):
    """优化模式枚举"""
    NONE = "none"           # 无优化
    LOCAL = "local"         # 局部优化（基本块内）
    GLOBAL = "global"       # 全局优化（跨基本块）
    LOOP = "loop"           # 循环优化（针对循环结构）
    ALL = "all"             # 全部优化

    @staticmethod
    def get_mode_from_user() -> 'OptimizationMode':
        """从用户输入获取优化模式"""
        print("\n" + "="*60)
        print("请选择优化模式:")
        print("="*60)
        print("0. NONE   - 无优化")
        print("1. LOCAL  - 局部优化（基本块内）")
        print("2. GLOBAL - 全局优化（跨基本块）")
        print("3. LOOP   - 循环优化（针对循环结构）")
        print("4. ALL    - 全部优化")
        print("="*60)

        while True:
            try:
                choice = input("请输入选择 (0-4, 默认 0): ").strip()
                if not choice:  # 直接回车，选择默认
                    return OptimizationMode.NONE

                choice_map = {
                    "0": OptimizationMode.NONE,
                    "1": OptimizationMode.LOCAL,
                    "2": OptimizationMode.GLOBAL,
                    "3": OptimizationMode.LOOP,
                    "4": OptimizationMode.ALL
                }

                if choice in choice_map:
                    selected_mode = choice_map[choice]
                    print(f"\n已选择: {selected_mode.value.upper()} 优化")
                    return selected_mode
                else:
                    print("无效选择，请输入 0-4 之间的数字")
            except KeyboardInterrupt:
                print("\n使用默认优化模式: NONE")
                return OptimizationMode.NONE
            except Exception as e:
                print(f"输入错误: {e}，使用默认优化模式: NONE")
                return OptimizationMode.NONE

# 错误定义
@dataclass
class CompileError:
    """编译错误类，记录错误的位置和信息"""
    line: int  # 错误所在行号
    column: int  # 错误所在列号
    token_value: str  # 引起错误的词素值
    message: str  # 错误信息

    def __str__(self) -> str:
        if self.line == 0 and self.column == 0:
            location = "文件末尾"
        else:
            location = f"第{self.line}行, 第{self.column}列"
        return f"{location}: {self.message} (当前词素: '{self.token_value}')"

# 类型系统（PL/0 子集）
class ValueType:
    INT = "int"
    BOOL = "bool"
    PROC = "proc"
    ERROR = "error"

# 四元式表示
@dataclass
class Quad:
    op: str
    arg1: Any = None
    arg2: Any = None
    res: Any = None
    comment: str = ""

    def __post_init__(self):
        if self.arg1 is None:
            self.arg1 = None
        if self.arg2 is None:
            self.arg2 = None
        if self.res is None:
            self.res = None

    def __str__(self) -> str:
        """格式化四元式为字符串，便于打印和调试"""
        cmt = f"  ; {self.comment}" if self.comment else ""

        def fmt(x: Any) -> str:
            if x is None:
                return "_"
            return str(x)

        return f"({self.op:10s}, {fmt(self.arg1):>8s}, {fmt(self.arg2):>8s}, {fmt(self.res):>8s}){cmt}"

    def copy(self) -> 'Quad':
        """创建四元式的深拷贝"""
        return Quad(self.op, self.arg1, self.arg2, self.res, self.comment)


class QuadBuilder:
    def __init__(self) -> None:
        self.quads: List[Quad] = []

    def next_quad(self) -> int:
        return len(self.quads)

    def emit(self, op: str, arg1: Any = None, arg2: Any = None, res: Any = None, comment: str = "") -> int:
        self.quads.append(Quad(op, arg1, arg2, res, comment))
        return len(self.quads) - 1

    def backpatch(self, addrs: Iterable[int], target: int) -> None:
        for i in addrs:
            if 0 <= i < len(self.quads):
                self.quads[i].res = target

    def patch_one(self, addr: int, target: int) -> None:
        self.backpatch([addr], target)

    def get_quad(self, index: int) -> Quad:
        return self.quads[index] if 0 <= index < len(self.quads) else None

    def set_quad(self, index: int, quad: Quad) -> None:
        if 0 <= index < len(self.quads):
            self.quads[index] = quad

# 控制流图 / 数据流图
@dataclass
class BasicBlock:
    bid: int
    start: int
    end: int  # inclusive
    succ: Set[int] = field(default_factory=set)
    pred: Set[int] = field(default_factory=set)
    is_loop_header: bool = False  # 是否为循环头
    loop_depth: int = 0  # 循环嵌套深度

    def __str__(self) -> str:
        loop_info = f" [L{self.loop_depth}]" if self.is_loop_header else ""
        return f"B{self.bid}{loop_info} [{self.start}..{self.end}]"


@dataclass
class ControlFlowGraph:
    blocks: List[BasicBlock]
    leader_to_bid: Dict[int, int]
    loops: List[Tuple[int, Set[int]]] = field(default_factory=list)  # 循环信息: (循环头, 循环体基本块集合)

    def to_dot(self) -> str:
        lines = ["digraph CFG {", '  node [shape=box];']
        for b in self.blocks:
            color = "lightblue" if b.is_loop_header else "white"
            label = f"B{b.bid}\\n{b.start}..{b.end}"
            if b.is_loop_header:
                label += f"\\nLoop L{b.loop_depth}"
            lines.append(f'  B{b.bid} [label="{label}" style="filled" fillcolor="{color}"];')
        for b in self.blocks:
            for s in sorted(b.succ):
                lines.append(f"  B{b.bid} -> B{s};")
        lines.append("}")
        return "\n".join(lines)


@dataclass
class DataFlowGraph:
    # def-use edges: def_quad_index -> use_quad_index
    def_use_edges: Set[Tuple[int, int]] = field(default_factory=set)

    def to_dot(self) -> str:
        lines = ["digraph DFG {", '  node [shape=circle];']
        for d, u in sorted(self.def_use_edges):
            lines.append(f"  n{d} -> n{u};")
        lines.append("}")
        return "\n".join(lines)

# 优化器类
class QuadOptimizer:
    """四元式优化器"""

    def __init__(self, quads: List[Quad], cfg: ControlFlowGraph, dfg: DataFlowGraph,
                 mode: OptimizationMode = OptimizationMode.NONE):
        # 直接使用传入的四元式列表（假定已经是Quad类型）
        self.quads = quads.copy()
        self.cfg = cfg
        self.dfg = dfg
        self.mode = mode
        self.optimized_count = 0
        self.optimization_log: List[str] = []
        self.loops = []  # 存储检测到的循环信息
        self.removed_indices: Set[int] = set()

    def log(self, message: str):
        """记录优化日志"""
        self.optimization_log.append(f"[优化] {message}")

    def optimize(self) -> Tuple[List[Quad], ControlFlowGraph, DataFlowGraph]:
        """执行优化，返回优化后的四元式、CFG和DFG"""

        # 检查是否需要优化
        if self.mode == OptimizationMode.NONE:
            return self.quads, self.cfg, self.dfg  # 直接返回原数据

        # 记录开始日志
        self.log(f"开始{self.mode.value}优化，原始四元式数量: {len(self.quads)}")

        # 执行各级优化（按顺序）
        if self.mode in [OptimizationMode.LOCAL, OptimizationMode.GLOBAL,
                         OptimizationMode.LOOP, OptimizationMode.ALL]:
            self._local_optimization()  # 局部优化

        if self.mode in [OptimizationMode.GLOBAL, OptimizationMode.LOOP,
                         OptimizationMode.ALL]:
            self._global_optimization()  # 全局优化

        if self.mode in [OptimizationMode.LOOP, OptimizationMode.ALL]:
            self._loop_optimization()  # 循环优化

        # 清理标记为删除的四元式，重新映射跳转地址
        optimized_quads = self._remove_and_remap_quads()

        # 记录完成日志
        self.log(f"优化完成，优化后四元式数量: {len(optimized_quads)}，共优化 {self.optimized_count} 处")

        # 重建CFG和DFG
        new_cfg = build_cfg_quads(optimized_quads)
        new_dfg = build_dfg_quads(optimized_quads, new_cfg)

        # 返回结果
        return optimized_quads, new_cfg, new_dfg

    def _remove_and_remap_quads(self) -> List[Quad]:
        """删除标记为删除的四元式，并更新跳转索引"""
        # 1. 构建旧索引到新索引的映射
        index_map = {}
        new_quads = []

        # 构建初始的索引映射（跳过标记为REMOVED的四元式）
        for old_idx, quad in enumerate(self.quads):
            if quad.op != "REMOVED":
                index_map[old_idx] = len(new_quads)
                new_quads.append(quad)
            else:
                self.removed_indices.add(old_idx)

        # 2. 更新所有跳转指令的目标地址
        def find_new_target(old_target: int) -> int:
            """查找旧目标地址对应的新目标地址"""
            # 如果目标地址在映射中，直接返回
            if old_target in index_map:
                return index_map[old_target]

            # 如果目标地址被删除，向前查找最近的有效地址
            new_target = old_target - 1
            while new_target >= 0:
                if new_target in index_map:
                    return index_map[new_target]
                new_target -= 1

            # 如果向前找不到，向后查找
            new_target = old_target + 1
            while new_target < len(self.quads):
                if new_target in index_map:
                    return index_map[new_target]
                new_target += 1

            # 如果都找不到，返回0（程序开头）
            return 0

        # 更新所有跳转指令的目标地址
        for quad in new_quads:
            # 检查是否为跳转指令
            if quad.op.startswith('J') or quad.op in ['JMP', 'JODD']:
                if isinstance(quad.res, int):
                    quad.res = find_new_target(quad.res)

        return new_quads

    # 局部优化
    def _local_optimization(self):
        self.log("执行局部优化（基本块内）")

        # 遍历所有基本块
        for block in self.cfg.blocks:
            self._optimize_basic_block(block)  # 对每个基本块进行优化

    def _optimize_basic_block(self, block: BasicBlock):
        """优化单个基本块"""
        # 常量传播
        self._constant_propagation_in_block(block)

        # 公共子表达式消除
        self._common_subexpression_elimination_in_block(block)

        # 死代码消除
        self._dead_code_elimination_in_block(block)

        # 代数简化
        self._algebraic_simplification_in_block(block)

    def _constant_propagation_in_block(self, block: BasicBlock):
        """基本块内的常量传播"""
        # 创建常量表（记录变量->常量值）
        const_table = {}

        # 遍历基本块内所有四元式
        for i in range(block.start, block.end + 1):
            if i >= len(self.quads):    # 边界检查
                break

            quad = self.quads[i]

            # 跳过已标记删除的
            if quad.op == "REMOVED":
                continue

            # 替换操作数为常量
            if quad.arg1 in const_table:
                quad.arg1 = const_table[quad.arg1]
                self.log(f"在{i}行替换arg1为常量{const_table[quad.arg1]}")

            if quad.arg2 in const_table:
                quad.arg2 = const_table[quad.arg2]
                self.log(f"在{i}行替换arg2为常量{const_table[quad.arg2]}")

            # 处理常量赋值，记录新的常量
            if quad.op == ":=" and isinstance(quad.arg1, (int, float)):
                if isinstance(quad.res, str):
                    const_table[quad.res] = quad.arg1
                    self.log(f"记录新常量: {quad.res} = {quad.arg1}")

            # 处理常量运算
            elif quad.op in ["+", "-", "*", "/"]:
                if isinstance(quad.arg1, (int, float)) and isinstance(quad.arg2, (int, float)):
                    try:
                        if quad.op == "+":
                            result = quad.arg1 + quad.arg2
                        elif quad.op == "-":
                            result = quad.arg1 - quad.arg2
                        elif quad.op == "*":
                            result = quad.arg1 * quad.arg2
                        elif quad.op == "/":
                            if quad.arg2 != 0:
                                result = quad.arg1 / quad.arg2
                            else:
                                continue

                        # 替换为常量赋值
                        self.quads[i] = Quad(":=", result, None, quad.res,
                                             f"{quad.comment} -> 常量传播")
                        const_table[quad.res] = result
                        self.optimized_count += 1
                        self.log(f"常量计算: {quad.arg1}{quad.op}{quad.arg2} = {result}")
                    except:
                        pass

            # 如果变量被重新赋值，从常量表删除
            if quad.res in const_table and quad.op in [":=", "+", "-", "*", "/", "READ"]:
                const_table.pop(quad.res, None)
                self.log(f"移除常量: {quad.res} 被重新赋值")

    def _common_subexpression_elimination_in_block(self, block: BasicBlock):
        """基本块内的公共子表达式消除"""
        # 创建表达式表（(op, arg1, arg2) -> 结果变量）
        expr_table = {}

        # 遍历基本块内所有四元式
        for i in range(block.start, block.end + 1):
            if i >= len(self.quads):
                break

            quad = self.quads[i]

            # 跳过已删除的
            if quad.op == "REMOVED":
                continue

            if quad.op in ["+", "-", "*", "/"]:
                expr_key = (quad.op, quad.arg1, quad.arg2)

                # 检查是否见过相同的表达式
                if expr_key in expr_table:
                    # 找到公共子表达式
                    existing_var = expr_table[expr_key]

                    # 替换为赋值语句（复用之前的结果）
                    self.quads[i] = Quad(":=", existing_var, None, quad.res,
                                         f"{quad.comment} -> 公共子表达式消除")
                    self.optimized_count += 1
                else:
                    # 记录表达式
                    expr_table[expr_key] = quad.res

    def _dead_code_elimination_in_block(self, block: BasicBlock):
        """基本块内的死代码消除"""
        # 收集块内所有使用的变量
        used_vars = set()

        # 向前扫描，收集所有被使用的变量
        for i in range(block.start, block.end + 1):
            if i >= len(self.quads):
                continue

            quad = self.quads[i]

            if quad.op == "REMOVED":
                continue

            # 收集使用的变量
            if isinstance(quad.arg1, str):
                used_vars.add(quad.arg1)
            if isinstance(quad.arg2, str):
                used_vars.add(quad.arg2)

        # 向后扫描，标记死代码
        for i in range(block.end, block.start - 1, -1):
            if i >= len(self.quads):
                continue

            quad = self.quads[i]

            # 跳过已删除的
            if quad.op == "REMOVED":
                continue

            # 检查是否为赋值语句
            if quad.op in [":=", "+", "-", "*", "/"] and isinstance(quad.res, str):
                # 如果结果变量没有被使用，且不是READ操作的结果
                if quad.res not in used_vars and quad.op != {"READ", "WRITE"}:
                    if not self._variable_might_be_used_later(quad.res, block):
                        # 标记为删除
                        self.quads[i].op = "REMOVED"
                        self.quads[i].comment = f"死代码消除: {quad.comment}"
                        self.optimized_count += 1
                    else:
                        pass
                else:
                    # 从使用集合中移除这个定义
                    used_vars.discard(quad.res)

            # 收集这个指令使用的变量
            if isinstance(quad.arg1, str):
                used_vars.add(quad.arg1)
            if isinstance(quad.arg2, str):
                used_vars.add(quad.arg2)

    def _variable_might_be_used_later(self, var: str, start_block: BasicBlock) -> bool:
        """检查变量是否可能在CFG的后续路径中被使用"""
        visited_blocks = set()
        blocks_to_check = [start_block.bid]

        while blocks_to_check:
            current_bid = blocks_to_check.pop(0)
            if current_bid in visited_blocks:
                continue

            visited_blocks.add(current_bid)
            current_block = self.cfg.blocks[current_bid]

            # 在当前块中查找变量使用
            for i in range(current_block.start, current_block.end + 1):
                if i >= len(self.quads):
                    continue

                quad = self.quads[i]
                if quad.op == "REMOVED":
                    continue

                # 检查变量是否在这个四元式中被使用
                if (quad.arg1 == var or quad.arg2 == var or
                        (quad.op == "JODD" and quad.arg1 == var)):
                    return True  # 变量被使用

            # 检查后继块
            for succ_bid in current_block.succ:
                if succ_bid not in visited_blocks:
                    blocks_to_check.append(succ_bid)

        return False  # 变量没有被使用

    def _algebraic_simplification_in_block(self, block: BasicBlock):
        """代数简化"""
        for i in range(block.start, block.end + 1):
            if i >= len(self.quads):
                break

            quad = self.quads[i]

            # 跳过已删除的
            if quad.op == "REMOVED":
                continue

            # 代数简化
            if quad.op == "+":
                if quad.arg2 == 0:
                    self.quads[i] = Quad(":=", quad.arg1, None, quad.res,
                                         f"{quad.comment} -> 代数简化 (+0)")
                    self.optimized_count += 1
                elif quad.arg1 == 0:
                    self.quads[i] = Quad(":=", quad.arg2, None, quad.res,
                                         f"{quad.comment} -> 代数简化 (0+)")
                    self.optimized_count += 1

            elif quad.op == "-" and quad.arg2 == 0:
                self.quads[i] = Quad(":=", quad.arg1, None, quad.res,
                                     f"{quad.comment} -> 代数简化 (-0)")
                self.optimized_count += 1

            elif quad.op == "*":
                if quad.arg2 == 1:
                    self.quads[i] = Quad(":=", quad.arg1, None, quad.res,
                                         f"{quad.comment} -> 代数简化 (*1)")
                    self.optimized_count += 1
                elif quad.arg1 == 1:
                    self.quads[i] = Quad(":=", quad.arg2, None, quad.res,
                                         f"{quad.comment} -> 代数简化 (1*)")
                    self.optimized_count += 1

            elif quad.op == "/" and quad.arg2 == 1:
                self.quads[i] = Quad(":=", quad.arg1, None, quad.res,
                                     f"{quad.comment} -> 代数简化 (/1)")
                self.optimized_count += 1

    # 全局优化
    def _global_optimization(self):
        """全局优化：跨基本块的优化"""
        self.log("执行全局优化")

        # 全局常量传播
        self._global_constant_propagation()

        # 全局公共子表达式消除
        self._global_common_subexpression_elimination()

        # 全局死代码消除
        self._global_dead_code_elimination()

    def _global_constant_propagation(self):
        """全局常量传播：考虑控制流和数据流"""
        block_const_in = [{} for _ in self.cfg.blocks] # 每个块入口的常量表
        block_const_out = [{} for _ in self.cfg.blocks] # 每个块出口的常量表

        # 初始化：除了入口块，其他块的IN为空
        # 入口块包含初始常量赋值
        entry_block = self.cfg.blocks[0]
        init_const = {}

        # 收集入口块的常量赋值
        for i in range(entry_block.start, entry_block.end + 1):
            quad = self.quads[i]
            if quad.op == ":=" and isinstance(quad.arg1, (int, float)):
                if isinstance(quad.res, str):
                    init_const[quad.res] = quad.arg1
        block_const_in[0] = init_const

        # 迭代数据流分析
        changed = True
        while changed:
            changed = False

            for block in self.cfg.blocks[1:]:  # 从第二个块开始
                # 合并前驱块的OUT作为当前块的IN
                new_in = {}
                for pred in block.pred:
                    # 第一个前驱：直接复制
                    if not new_in:
                        new_in = block_const_out[pred].copy()
                    else:
                        # 其他前驱：取交集，只保留在所有前驱中都相同且为常量的变量
                        common_vars = set(new_in.keys()) & set(block_const_out[pred].keys())
                        to_remove = []
                        for var in new_in:
                            if var not in common_vars:
                                to_remove.append(var)
                            # 变量在不同前驱中有不同值，不是常量
                            elif new_in[var] != block_const_out[pred].get(var):
                                to_remove.append(var)
                        for var in to_remove:
                            del new_in[var]

                # 检查IN是否有变化
                if new_in != block_const_in[block.bid]:
                    block_const_in[block.bid] = new_in
                    changed = True
                    self.log(f"基本块{bid}的IN更新为: {new_in}")

                # 计算当前块的OUT
                const_table = block_const_in[block.bid].copy()
                for i in range(block.start, block.end + 1):
                    quad = self.quads[i]
                    if quad.op == "REMOVED":
                        continue

                    # 替换操作数为常量
                    if isinstance(quad.arg1, str) and quad.arg1 in const_table:
                        quad.arg1 = const_table[quad.arg1]

                    if isinstance(quad.arg2, str) and quad.arg2 in const_table:
                        quad.arg2 = const_table[quad.arg2]

                    # 处理常量赋值
                    if quad.op == ":=" and isinstance(quad.arg1, (int, float)):
                        if isinstance(quad.res, str):
                            const_table[quad.res] = quad.arg1

                    # 如果变量被重新赋值，从常量表中移除
                    elif quad.op in [":=", "+", "-", "*", "/", "READ"] and isinstance(quad.res, str):
                        const_table.pop(quad.res, None)

                if const_table != block_const_out[block.bid]:
                    block_const_out[block.bid] = const_table
                    changed = True

    def _global_common_subexpression_elimination(self):
        """全局公共子表达式消除"""
        # 创建全局表达式表
        expr_table = {}

        # 遍历所有四元式
        for i, quad in enumerate(self.quads):
            if quad.op == "REMOVED":
                continue

            if quad.op in ["+", "-", "*", "/"]:
                expr_key = (quad.op, quad.arg1, quad.arg2)

                if expr_key in expr_table:
                    # 找到公共子表达式
                    existing_quad_idx = expr_table[expr_key]
                    existing_var = self.quads[existing_quad_idx].res

                    # 替换为赋值
                    self.quads[i] = Quad(":=", existing_var, None, quad.res,
                                         f"{quad.comment} -> 全局公共子表达式消除")
                    self.optimized_count += 1
                else:
                    # 记录表达式
                    expr_table[expr_key] = i

    def _global_dead_code_elimination(self):
        """全局死代码消除"""
        # 收集所有被使用的变量
        used_vars = set()

        # 收集所有被使用的变量（从def-use边）
        for d, u in self.dfg.def_use_edges:
            def_quad = self.quads[d]
            use_quad = self.quads[u]

            if def_quad.op != "REMOVED" and use_quad.op != "REMOVED":
                if isinstance(def_quad.res, str):
                    used_vars.add(def_quad.res)

        # 收集WRITE、JMP等指令使用的变量
        for i, quad in enumerate(self.quads):
            if quad.op == "REMOVED":
                continue

            # WRITE指令/条件跳转使用的变量
            if quad.op in ["WRITE", "JODD", "J<", "J<=", "J>", "J>=", "J=", "J<>"]:
                if isinstance(quad.arg1, str):
                    used_vars.add(quad.arg1)
                if isinstance(quad.arg2, str):
                    used_vars.add(quad.arg2)

        # 标记死代码
        for i, quad in enumerate(self.quads):
            if quad.op == "REMOVED":
                continue

            # 检查是否为赋值语句
            if quad.op in [":=", "+", "-", "*", "/"] and isinstance(quad.res, str):
                # 判断：如果结果变量没有被使用，并且不是READ或WRITE操作
                if quad.res not in used_vars and quad.op != {"READ", "WRITE"}:
                    self.quads[i].op = "REMOVED"
                    self.quads[i].comment = f"全局死代码消除: {quad.comment}"
                    self.optimized_count += 1

    # 循环优化
    def _loop_optimization(self):
        """循环优化"""
        self.log("执行循环优化")

        # 识别循环
        self._detect_loops()

        # 循环不变式外提
        self._loop_invariant_code_motion()

    def _detect_loops(self):
        """循环检测"""
        # 清空循环列表
        self.loops = []

        # 构建支配树信息
        dominators = self._compute_dominators()

        # 检测回边
        for block in self.cfg.blocks:
            # 检查每个后继
            for succ in block.succ:
                if succ in dominators[block.bid]:  # succ支配block，形成回边
                    # 找到循环头（succ）和循环体
                    loop_body = set()
                    worklist = [block.bid]  # 从回边的起点开始
                    visited = set()

                    while worklist:
                        current = worklist.pop()
                        # 如果到达循环头或已访问过，跳过
                        if current == succ or current in visited:
                            continue

                        loop_body.add(current)
                        visited.add(current)

                        # 添加所有前驱（除了循环头）
                        for pred in self.cfg.blocks[current].pred:
                            if pred != succ and pred not in visited:
                                worklist.append(pred)

                    loop_body.add(succ)  # 包含循环头
                    self.loops.append((succ, loop_body))

                    # 标记循环头
                    self.cfg.blocks[succ].is_loop_header = True
                    self.cfg.blocks[succ].loop_depth += 1

                    self.log(f"识别到自然循环: 循环头 B{succ}, 循环体包含 {len(loop_body)} 个基本块")

    def _compute_dominators(self):
        """计算支配关系"""
        n = len(self.cfg.blocks)
        # 初始化：所有块被所有块支配
        dominators = [set(range(n)) for _ in range(n)]

        # 入口块只支配自己
        entry = 0
        dominators[entry] = {entry}

        changed = True
        while changed:
            changed = False
            for i in range(1, n):  # 跳过入口块
                # 前驱块的支配者交集
                new_dom = set(range(n))
                for pred in self.cfg.blocks[i].pred:
                    new_dom &= dominators[pred]
                new_dom.add(i)  # 加上自己

                # 检查是否有变化
                if new_dom != dominators[i]:
                    dominators[i] = new_dom
                    changed = True

        return dominators

    def _loop_invariant_code_motion(self):
        """改进的循环不变式外提 - 修复索引问题并更新跳转目标"""

        # 首先，定义一个内部辅助函数来判断跳转指令
        def is_jump_instruction(quad: Quad) -> bool:
            """判断是否为跳转指令"""
            jump_ops = {"JMP", "JODD", "J<", "J<=", "J>", "J>=", "J=", "J<>"}
            return quad.op in jump_ops

        def find_nearest_valid_quad(target: int) -> int:
            """查找最接近的有效四元式索引"""
            # 首先尝试向前查找
            forward_target = target
            while forward_target < len(self.quads) and self.quads[forward_target].op == "REMOVED":
                forward_target += 1

            if forward_target < len(self.quads):
                return forward_target

            # 如果向前找不到，向后查找
            backward_target = target - 1
            while backward_target >= 0 and self.quads[backward_target].op == "REMOVED":
                backward_target -= 1

            if backward_target >= 0:
                return backward_target

            # 如果都找不到，返回0（程序开头）
            return 0

        # 主逻辑开始
        for loop_head, loop_body in self.loops:
            self.log(f"处理循环 {loop_head}，循环体包含 {len(loop_body)} 个基本块")

            # 收集循环内所有变量定义信息
            loop_defs = set()  # 在循环内定义的变量
            loop_uses = set()  # 在循环内使用的变量

            # 先收集循环内的所有四元式
            loop_quads = []
            for block_idx in loop_body:
                block = self.cfg.blocks[block_idx]
                end = min(block.end + 1, len(self.quads))
                for i in range(block.start, end):
                    quad = self.quads[i]
                    if quad.op == "REMOVED":
                        continue
                    loop_quads.append((i, quad))

            # 第一轮：收集所有变量信息
            for i, quad in loop_quads:
                # 记录定义
                if quad.res and isinstance(quad.res, str):
                    loop_defs.add(quad.res)

                # 记录使用
                if isinstance(quad.arg1, str):
                    loop_uses.add(quad.arg1)
                if isinstance(quad.arg2, str):
                    loop_uses.add(quad.arg2)

            self.log(f"循环内定义的变量: {loop_defs}")
            self.log(f"循环内使用的变量: {loop_uses}")

            # 识别循环不变式
            invariant_quads = []

            # 首先识别简单不变式：操作数都在循环外定义的
            for i, quad in loop_quads:
                if quad.op in ["+", "-", "*", "/"]:
                    # 检查操作数是否在循环内定义
                    arg1_in_loop = isinstance(quad.arg1, str) and quad.arg1 in loop_defs
                    arg2_in_loop = isinstance(quad.arg2, str) and quad.arg2 in loop_defs

                    # 如果两个操作数都不在循环内定义，则是循环不变式
                    if (not arg1_in_loop) and (not arg2_in_loop):
                        invariant_quads.append((i, quad))
                        self.log(f"识别为不变式(算术): {quad}")
                        continue

                    # 特殊情况：操作数是常量
                    if (isinstance(quad.arg1, (int, float)) or
                        (isinstance(quad.arg1, str) and quad.arg1 not in loop_defs)) and \
                            (isinstance(quad.arg2, (int, float)) or
                             (isinstance(quad.arg2, str) and quad.arg2 not in loop_defs)):
                        invariant_quads.append((i, quad))
                        self.log(f"识别为不变式(常量运算): {quad}")

            # 识别其他不变式：赋值语句
            for i, quad in loop_quads:
                if quad.op == ":=":
                    # 如果右侧是常量，或者变量不在循环内定义
                    if isinstance(quad.arg1, (int, float)) or \
                            (isinstance(quad.arg1, str) and quad.arg1 not in loop_defs):
                        invariant_quads.append((i, quad))
                        self.log(f"识别为不变式(赋值): {quad}")

            # 外提不变式
            if invariant_quads:
                # 按索引降序排序，这样从后往前处理可以避免索引变化
                invariant_quads.sort(key=lambda x: x[0], reverse=True)

                # 获取循环头基本块
                loop_header_block = self.cfg.blocks[loop_head]
                insert_pos = loop_header_block.start

                # 记录已经插入的数量，用于更新跳转目标
                inserted_count = 0

                # 记录需要更新的跳转目标：旧索引 -> 新索引（对于被外提的四元式）
                index_updates = {}

                for idx, quad in invariant_quads:
                    # 创建新的四元式
                    if quad.op in ["+", "-", "*", "/"]:
                        new_quad = Quad(quad.op, quad.arg1, quad.arg2, quad.res,
                                        f"{quad.comment} -> 循环不变式外提")
                    else:  # ":="
                        new_quad = Quad(":=", quad.arg1, None, quad.res,
                                        f"{quad.comment} -> 循环不变式外提")

                    # 在指定位置插入
                    self.quads.insert(insert_pos, new_quad)
                    self.log(f"在位置{insert_pos}插入不变式: {new_quad}")

                    # 记录索引更新：旧索引 -> 新插入位置
                    index_updates[idx] = insert_pos

                    # 标记原四元式为删除
                    original_idx = idx + inserted_count + 1

                    if original_idx < len(self.quads):
                        self.quads[original_idx].op = "REMOVED"
                        self.quads[original_idx].comment = f"循环不变式外提: 已移动到循环外"
                        self.log(f"标记原位置{original_idx}为删除")
                    else:
                        self.log(f"警告：索引{original_idx}超出范围")

                    # 更新已插入数量
                    inserted_count += 1
                    self.optimized_count += 1

                # 现在更新所有跳转指令的目标地址
                if inserted_count > 0:
                    self.log(f"开始更新跳转目标，插入数量: {inserted_count}")

                    # 遍历所有四元式，更新跳转目标
                    for i, quad in enumerate(self.quads):
                        if quad.op == "REMOVED":
                            continue

                        # 检查是否为跳转指令
                        if is_jump_instruction(quad):
                            if isinstance(quad.res, int):
                                old_target = quad.res
                                new_target = old_target

                                # 1.跳转目标是被外提的四元式
                                if old_target in index_updates:
                                    new_target = index_updates[old_target]
                                    self.log(f"指令{i}: 跳转目标 {old_target} 被外提到 {new_target}")

                                # 2.跳转目标在插入位置之后（需要加上插入的数量）
                                elif old_target >= insert_pos:
                                    new_target = old_target + inserted_count
                                    self.log(f"指令{i}: 跳转目标 {old_target} 在插入位置后，更新为 {new_target}")

                                # 3.跳转目标指向被标记为删除的四元式
                                # 查找最接近的有效四元式
                                if new_target < len(self.quads) and self.quads[new_target].op == "REMOVED":
                                    actual_target = find_nearest_valid_quad(new_target)
                                    if actual_target != new_target:
                                        self.log(f"指令{i}: 跳转目标 {new_target} 被删除，重定向到 {actual_target}")
                                        new_target = actual_target

                                # 更新跳转目标
                                if new_target != old_target:
                                    quad.res = new_target

                self.log(f"循环 {loop_head} 中成功外提了 {len(invariant_quads)} 个循环不变式，并更新了跳转目标")
            else:
                self.log(f"循环 {loop_head} 中没有找到可外提的循环不变式")

# CFG / DFG builders
def build_cfg_quads(quads: List[Quad]) -> ControlFlowGraph:
    """修复控制流图构建"""
    if not quads:
        return ControlFlowGraph(blocks=[], leader_to_bid={})

    leaders: Set[int] = {0}

    # 过程开始是leader
    for i, q in enumerate(quads):
        if q.op == "PROC_BEGIN":
            leaders.add(i)

    # 跳转目标和跳转后的指令是leader
    for i, q in enumerate(quads):
        if q.op in {"JMP", "JODD", "J<", "J<=", "J>", "J>=", "J=", "J<>"}:
            # 跳转目标
            if isinstance(q.res, int) and 0 <= q.res < len(quads):
                leaders.add(q.res)
            # 跳转后的指令（如果有）
            if i + 1 < len(quads):
                leaders.add(i + 1)

        # 条件跳转的false分支是跳转后的指令
        if q.op in {"JODD", "J<", "J<=", "J>", "J>=", "J=", "J<>"}:
            if i + 1 < len(quads):
                leaders.add(i + 1)

    # 过程结束后的指令是leader（如果有多个过程）
    for i, q in enumerate(quads):
        if q.op == "PROC_END" and i + 1 < len(quads):
            leaders.add(i + 1)

    # 构建基本块
    sorted_leaders = sorted(leaders)
    blocks: List[BasicBlock] = []
    leader_to_bid: Dict[int, int] = {}

    for bid, start in enumerate(sorted_leaders):
        end = (sorted_leaders[bid + 1] - 1) if bid + 1 < len(sorted_leaders) else len(quads) - 1
        # 确保end不小于start
        end = max(start, end)

        b = BasicBlock(bid=bid, start=start, end=end)
        blocks.append(b)
        leader_to_bid[start] = bid

    # 构建边
    def block_of(pc: int) -> int:
        for b in blocks:
            if b.start <= pc <= b.end:
                return b.bid
        # 如果找不到，返回最近的块
        for i, b in enumerate(blocks):
            if b.start > pc:
                return max(0, i - 1)
        return len(blocks) - 1

    for b in blocks:
        last = quads[b.end]

        if last.op == "JMP":
            if isinstance(last.res, int):
                target_bid = block_of(last.res)
                if target_bid != b.bid:  # 避免自环（除非是循环）
                    b.succ.add(target_bid)

        elif last.op in {"JODD", "J<", "J<=", "J>", "J>=", "J=", "J<>"}:
            # true分支
            if isinstance(last.res, int):
                target_bid = block_of(last.res)
                if target_bid != b.bid:
                    b.succ.add(target_bid)

            # false分支（顺序执行）
            if b.end + 1 < len(quads):
                next_bid = block_of(b.end + 1)
                if next_bid != b.bid:
                    b.succ.add(next_bid)

        elif last.op == "PROC_END":
            # 过程结束，没有后继
            pass

        else:
            # 顺序执行
            if b.end + 1 < len(quads):
                next_bid = block_of(b.end + 1)
                if next_bid != b.bid:
                    b.succ.add(next_bid)

    # 构建前驱边
    for b in blocks:
        for s in b.succ:
            if 0 <= s < len(blocks):
                blocks[s].pred.add(b.bid)

    return ControlFlowGraph(blocks=blocks, leader_to_bid=leader_to_bid)


def build_dfg_quads(quads: List[Quad], cfg: ControlFlowGraph) -> DataFlowGraph:
    """构建更精确的 def-use 数据流图（逐指令级）"""

    def is_var(x: Any) -> bool:
        return isinstance(x, str) and "@" in x

    def defs(q: Quad) -> Optional[str]:
        if q.op in {":=", "+", "-", "*", "/", "READ"}:
            return q.res if is_var(q.res) else None
        return None

    def uses(q: Quad) -> List[str]:
        u: List[str] = []
        if q.op in {":=", "WRITE", "PARAM"}:
            if is_var(q.arg1):
                u.append(q.arg1)
        elif q.op in {"+", "-", "*", "/"}:
            if is_var(q.arg1):
                u.append(q.arg1)
            if is_var(q.arg2):
                u.append(q.arg2)
        elif q.op in {"JODD"}:
            if is_var(q.arg1):
                u.append(q.arg1)
        elif q.op in {"J<", "J<=", "J>", "J>=", "J=", "J<>"}:
            if is_var(q.arg1):
                u.append(q.arg1)
            if is_var(q.arg2):
                u.append(q.arg2)
        return u


    # 1. 收集所有定义点
    all_defs_by_var: Dict[str, Set[int]] = {}
    for i, q in enumerate(quads):
        d = defs(q)
        if d:
            all_defs_by_var.setdefault(d, set()).add(i)

    # 2. 块级 gen/kill 分析
    gen: List[Set[int]] = [set() for _ in cfg.blocks]
    kill: List[Set[int]] = [set() for _ in cfg.blocks]

    for b in cfg.blocks:
        last_def: Dict[str, int] = {}
        for i in range(b.start, b.end + 1):
            d = defs(quads[i])
            if d:
                last_def[d] = i
        for v, d_i in last_def.items():
            gen[b.bid].add(d_i)
            kill[b.bid].update(all_defs_by_var.get(v, set()) - {d_i})


    # 3. 块级迭代（计算 reaching definitions）
    IN: List[Set[int]] = [set() for _ in cfg.blocks]
    OUT: List[Set[int]] = [set() for _ in cfg.blocks]

    changed = True
    while changed:
        changed = False
        for b in cfg.blocks:
            new_in: Set[int] = set()
            for p in b.pred:
                new_in |= OUT[p]
            new_out = gen[b.bid] | (new_in - kill[b.bid])
            if new_in != IN[b.bid] or new_out != OUT[b.bid]:
                IN[b.bid], OUT[b.bid] = new_in, new_out
                changed = True


    # 4. 精确 def-use 边（指令级）
    def_to_var: Dict[int, str] = {}
    for v, ds in all_defs_by_var.items():
        for d_i in ds:
            def_to_var[d_i] = v

    edges: Set[Tuple[int, int]] = set()
    for b in cfg.blocks:
        # 初始化：块入口能到达的定义
        active_defs: Dict[str, Set[int]] = {}
        for d_i in IN[b.bid]:
            v = def_to_var.get(d_i)
            if v:
                active_defs.setdefault(v, set()).add(d_i)

        # 顺序扫描块内部每条指令
        for i in range(b.start, b.end + 1):
            q = quads[i]
            # 对使用变量：从所有当前活动定义连边
            for var in uses(q):
                for d_i in sorted(active_defs.get(var, set())):
                    edges.add((d_i, i))
            # 更新定义点
            d = defs(q)
            if d:
                active_defs[d] = {i}

    return DataFlowGraph(def_use_edges=edges)


def format_quad_listing(quads: List[Quad]) -> str:
    """格式化四元式列表"""
    return "\n".join([f"{i:04d}: {q}" for i, q in enumerate(quads)])


# 导出必要的类和函数
__all__ = [
    "OptimizationMode",
    "QuadOptimizer",
    "format_quad_listing",
    "Quad",
    "QuadBuilder",
    "ControlFlowGraph",
    "DataFlowGraph",
    "BasicBlock",
    "CompileError",
    "ValueType",
    "build_cfg_quads",
    "build_dfg_quads",
]