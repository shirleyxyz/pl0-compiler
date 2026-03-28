# 入口：
#   词法分析
#   -> 语法分析（仅语法）
#   -> 一遍扫描前端（AST + 符号表）
#   -> 语义分析 + 四元式 IR（复用符号表）
#   -> CFG / DFG
#   -> 优化

import sys
from pathlib import Path
from typing import Any, Dict, Set

from lexical_analysis import LexicalAnalyzer
from parser_fixed import PL0SyntaxAnalyzer
from pl0_frontend_onepass import PL0OnePassParser, SymbolKind, SymbolEntry, SymbolTable
from semantic_quad_codegen_onepass import PL0SemanticQuadGen, format_quad_listing
from quad_optimizer import QuadOptimizer, OptimizationMode
from target_codegen import (
    TargetCodeGenerator, Instruction, format_instruction_listing,
    execute_target_code, VirtualMachine
)

# Token 打印（保持你原来的表头与"内部码=数字、类别=KEYWORD/IDENTIFIER/..."）
def print_tokens(tokens):
    print("行号      列号      Token类型       词素            内部码     类别")
    print("-" * 70)
    for t in tokens:
        type_name = t.token_code
        lexeme = str(t.value)

        # 关键：内部码用 get_internal_code()（数字），类别用 get_category()
        internal_code = ""
        category = ""
        if hasattr(t, "get_internal_code"):
            internal_code = str(t.get_internal_code())
        if hasattr(t, "get_category"):
            category = str(t.get_category())

        print(
            f"{t.line:4d} {t.column:6d}  "
            f"{type_name:<12s}  {lexeme:<14s}  "
            f"{internal_code:<8s}  {category:<10s}"
        )

# 符号表打印：除了 symtab.dump() 还递归打印每个过程挂载的 _scope
def _format_entry_line(name: str, e: SymbolEntry) -> str:
    # 对齐风格尽量贴近 SymbolTable.dump()
    kind = getattr(e.kind, "value", str(e.kind))
    level = getattr(e, "level", "?")
    value = getattr(e, "value", None)
    addr = getattr(e, "addr", None)
    params = getattr(e, "params", [])
    return f"{name:<12s} kind={kind:<9s} level={level} value={value} addr={addr} params={params}"


def _dump_scope_dict(scope: Dict[str, SymbolEntry], header: str) -> str:
    lines = [header]
    for name in sorted(scope.keys()):
        lines.append(_format_entry_line(name, scope[name]))
    return "\n".join(lines)


def dump_symbol_table_full(symtab: SymbolTable) -> str:
    out_lines = []
    # 1) 原始 dump（保留你现有输出）
    if hasattr(symtab, "dump"):
        out_lines.append(symtab.dump().rstrip())
    else:
        out_lines.append("(Symbol table has no dump() method)")

    # 2) 递归打印挂载的局部 scope
    visited_scopes: Set[int] = set()

    def walk_proc_scope(proc_name: str, proc_entry: SymbolEntry, depth: int) -> None:
        scope = getattr(proc_entry, "_scope", None)
        if not isinstance(scope, dict):
            return
        sid = id(scope)
        if sid in visited_scopes:
            return
        visited_scopes.add(sid)

        # 用 scope 内条目的 level 来标注（一般是 1/2/...）
        lvl = None
        for e in scope.values():
            if hasattr(e, "level"):
                lvl = e.level
                break
        if lvl is None:
            lvl = depth  # 兜底

        indent = "  " * depth
        header = f"{indent}== Scope level {lvl} ==  (procedure {proc_name})"
        out_lines.append(_dump_scope_dict(scope, header))

        # 继续找嵌套过程
        for name, e in scope.items():
            if getattr(e, "kind", None) == SymbolKind.PROC:
                walk_proc_scope(name, e, depth + 1)

    # 从全局 scope 开始找 procedure
    if getattr(symtab, "scopes", None):
        global_scope = symtab.scopes[0]
        for name, e in global_scope.items():
            if getattr(e, "kind", None) == SymbolKind.PROC:
                walk_proc_scope(name, e, depth=1)

    return "\n".join(out_lines).rstrip()

# main
def main():
    src_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("test2.txt")
    source = src_path.read_text(encoding="utf-8")

    print("=" * 70)
    print(f"INPUT FILE: {src_path}")
    print("=" * 70)
    print(source.strip())
    print()

    
    # 1) 词法分析
    print("=" * 70)
    print("LEXICAL ANALYSIS (TOKENS)")
    print("=" * 70)

    lexer = LexicalAnalyzer(source)
    tokens = lexer.analyze()

    if lexer.has_errors():
        print("[LEX ERROR]")
        lexer.print_errors()
        return

    print_tokens(tokens)
    print()

    
    # 2) 语法分析（纯语法）
    print("=" * 70)
    print("SYNTAX ANALYSIS (GRAMMAR ONLY)")
    print("=" * 70)

    syn = PL0SyntaxAnalyzer(tokens)
    syn.parse()

    if syn.has_errors():
        print("[SYNTAX ERROR]")
        syn.print_errors()
        return

    print("[OK] Syntax analysis passed.\n")

    
    # 3) 一遍扫描前端（AST + 符号表）
    print("=" * 70)
    print("ONE-PASS FRONTEND (AST + SYMBOL TABLE)")
    print("=" * 70)

    frontend = PL0OnePassParser(tokens)
    ast, symtab, front_errors = frontend.parse()

    if front_errors:
        print("[FRONTEND ERROR]")
        for e in front_errors:
            print(e)
        return

    print("---- AST (from one-pass frontend) ----")
    if ast and hasattr(ast, "pretty"):
        print(ast.pretty())
    else:
        print("(AST unavailable)")

    print("\n---- SYMBOL TABLE (before semantic analysis) ----")
    print(dump_symbol_table_full(symtab))

    # 4) 语义分析 + 四元式（复用符号表）
    print("=" * 70)
    print("SEMANTIC ANALYSIS + QUAD IR (REUSE SYMBOL TABLE)")
    print("=" * 70)

    gen = PL0SemanticQuadGen(tokens, symtab)
    quads, symtab2, sem_errors, cfg, dfg = gen.compile()

    if sem_errors:
        print("[SEMANTIC ERROR]")
        for e in sem_errors:
            print(e)
        return

    print("---- SYMBOL TABLE (after semantic / codegen) ----")
    print(dump_symbol_table_full(symtab2))

    print("\n---- QUADRUPLES (IR) ----")
    print(format_quad_listing(quads))

    print("\n---- CFG (DOT format) ----")
    print(cfg.to_dot())

    print("\n---- DFG (DOT format, def-use) ----")
    print(dfg.to_dot())

    # 5) 优化
    print("\n" + "=" * 70)
    print("OPTIMIZATION")
    print("=" * 70)
    # 初始化变量，确保在优化分支内外都能访问
    optimized_quads = quads  # 默认使用原始四元式
    optimized_cfg = cfg
    optimized_dfg = dfg
    # 选择优化方法
    print("\n请选择优化方法：")
    print("1. 全局优化")
    print("2. 局部优化")
    print("3. 循环优化")
    print("4. 全部优化")
    print("5. 无优化")

    while True:
        try:
            choice = input("\n请输入选择 (1-5, 默认 5): ").strip()
            if not choice:  # 直接回车，选择默认
                choice = "5"

            choice_map = {
                "1": OptimizationMode.GLOBAL,
                "2": OptimizationMode.LOCAL,
                "3": OptimizationMode.LOOP,
                "4": OptimizationMode.ALL,
                "5": OptimizationMode.NONE
            }

            if choice in choice_map:
                optimize_mode = choice_map[choice]
                mode_name = "无优化" if choice == "5" else optimize_mode.value.upper() + " 优化"
                print(f"\n已选择: {mode_name}")
                break
            else:
                print("无效选择，请输入 1-5 之间的数字")
        except KeyboardInterrupt:
            print("\n使用默认优化模式: 无优化")
            optimize_mode = OptimizationMode.NONE
            break
        except Exception as e:
            print(f"输入错误: {e}，使用默认优化模式: 无优化")
            optimize_mode = OptimizationMode.NONE
            break

    # 如果需要优化，则进行优化
    if optimize_mode != OptimizationMode.NONE:
        print("\n正在应用优化...")

        # 确保所有基本块都有必要的属性
        for block in cfg.blocks:
            # 确保 loop_depth 属性存在
            if not hasattr(block, 'loop_depth'):
                block.loop_depth = 0
            # 确保 is_loop_header 属性存在
            if not hasattr(block, 'is_loop_header'):
                block.is_loop_header = False

        # 注意：这里不再重新构建CFG和DFG，而是使用之前生成的
        # 因为优化器内部会处理四元式的修改

        optimizer = QuadOptimizer(quads, cfg, dfg, optimize_mode)
        optimized_quads, optimized_cfg, optimized_dfg = optimizer.optimize()

        print("\n---- 优化后的四元式 ----")
        print(format_quad_listing(optimized_quads))

        print("\n---- 优化后的 CFG (DOT format) ----")
        print(optimized_cfg.to_dot())

        print("\n---- 优化后的 DFG (DOT format, def-use) ----")
        print(optimized_dfg.to_dot())

        # 输出优化日志
        if optimizer.optimization_log:
            print("\n---- 优化日志 ----")
            for log in optimizer.optimization_log:
                print(log)

        print(
            f"\n优化完成！共优化 {optimizer.optimized_count} 处，四元式数量从 {len(quads)} 减少到 {len(optimized_quads)}")
    else:
        print("\n跳过优化步骤。")

    # ========================================================
    # 6. 目标代码生成
    # ========================================================
    print("\n" + "=" * 70)
    print("阶段 6: 目标代码生成")
    print("=" * 70)
    optimized_quads = quads
    # 使用优化后的四元式生成目标代码
    target_gen = TargetCodeGenerator(optimized_quads, symtab2)
    target_code = target_gen.generate()

    print("\n生成的目标代码:")
    print(format_instruction_listing(target_code))

    # ========================================================
    # 7. 虚拟机执行
    # ========================================================
    print("\n" + "=" * 70)
    print("阶段 7: 虚拟机执行")
    print("=" * 70)

    # 执行目标代码，但要设置max_instructions避免无限循环
    vm = VirtualMachine(target_code, memory_size=50)
    vm.max_instructions = 5000  # 设置合理的限制
    vm.execute()

    print("\n" + "=" * 70)
    print("编译与执行完成!")
    print("=" * 70)

if __name__ == "__main__":
    main()