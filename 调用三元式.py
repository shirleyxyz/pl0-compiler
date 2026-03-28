# 三元式版语义分析 + 中间代码生成
#   词法分析
# → 语法分析（仅语法）
# → 一趟前端（AST + 符号表）
# → 语义分析 + 三元式 IR + CFG / DFG（复用符号表）

import sys
from pathlib import Path
from lexical_analysis import LexicalAnalyzer
from parser_fixed import PL0SyntaxAnalyzer
from pl0_frontend_onepass import PL0OnePassParser, SymbolKind, SymbolEntry, SymbolTable
from semantic_triple_codegen_onepass import (
    PL0SemanticTripleGen,
    format_triple_listing,
)

# 符号表完整打印（支持全局 + 各过程局部作用域）
def _format_entry_line(name: str, e: SymbolEntry) -> str:
    kind = getattr(e, "kind", None)
    level = getattr(e, "level", "?")
    value = getattr(e, "value", None)
    addr = getattr(e, "addr", None)
    params = getattr(e, "params", [])
    kind_str = kind.value if hasattr(kind, "value") else str(kind)
    return f"{name:<12s} kind={kind_str:<9s} level={level} value={value} addr={addr} params={params}"

def dump_symbol_table_full(symtab: SymbolTable) -> str:
    """递归打印符号表，包括各 procedure 的局部作用域"""
    lines = []
    if hasattr(symtab, "dump"):
        lines.append(symtab.dump().rstrip())

    visited = set()

    def walk_proc_scope(proc_name, proc_entry, depth=1):
        scope = getattr(proc_entry, "_scope", None)
        if not isinstance(scope, dict) or id(scope) in visited:
            return
        visited.add(id(scope))

        header = f"{'  '*depth}== Scope level {proc_entry.level + 1} ==  (procedure {proc_name})"
        lines.append(header)
        for name, entry in scope.items():
            lines.append(_format_entry_line(name, entry))

        # 递归子过程
        for name, entry in scope.items():
            if getattr(entry, "kind", None) == SymbolKind.PROC:
                walk_proc_scope(name, entry, depth + 1)

    if getattr(symtab, "scopes", None):
        global_scope = symtab.scopes[0]
        for name, entry in global_scope.items():
            if getattr(entry, "kind", None) == SymbolKind.PROC:
                walk_proc_scope(name, entry)

    return "\n".join(lines)

# Token 打印（含：内部码 + 类别）
def print_tokens(tokens):
    print("行号      列号      Token类型       词素            内部码     类别")
    print("-" * 70)
    for t in tokens:
        internal_code = t.get_internal_code()
        category = t.get_category()
        print(
            f"{t.line:4d} {t.column:6d}  "
            f"{t.token_code:<12s}  {str(t.value):<14s}  "
            f"{internal_code:<8d}  {category:<10s}"
        )

# 主流程
def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("test.txt")
    source = src.read_text(encoding="utf-8")

    print("=" * 70)
    print("SOURCE")
    print("=" * 70)
    print(source)
    print()

    # 1. 词法分析
    print("=" * 70)
    print("LEXICAL ANALYSIS (TOKENS)")
    print("=" * 70)

    lexer = LexicalAnalyzer(source)
    tokens = lexer.analyze()

    if lexer.has_errors():
        print("[LEXICAL ERRORS]")
        for e in lexer.get_errors():
            print(e)
        return

    print_tokens(tokens)

    # 2. 语法分析
    print("\n" + "=" * 70)
    print("SYNTAX ANALYSIS (GRAMMAR ONLY)")
    print("=" * 70)

    syn = PL0SyntaxAnalyzer(tokens)
    syn.parse()
    if syn.errors:
        print("[SYNTAX ERRORS]")
        for e in syn.errors:
            print(e)
        return

    print("[OK] Syntax passed")

    # 3. 一趟前端（AST + 符号表）
    print("\n" + "=" * 70)
    print("ONE-PASS FRONTEND (AST + SYMBOL TABLE)")
    print("=" * 70)

    op = PL0OnePassParser(tokens)
    ast, symtab, front_errors = op.parse()

    if front_errors:
        print("[FRONTEND ERRORS]")
        for e in front_errors:
            print(e)
        return

    print("---- AST ----")
    if ast and hasattr(ast, "pretty"):
        print(ast.pretty())

    print("\n---- SYMBOL TABLE (before semantic) ----")
    print(dump_symbol_table_full(symtab))

    # 4. 语义分析 + 三元式 IR（复用符号表）
    print("\n" + "=" * 70)
    print("SEMANTIC ANALYSIS + TRIPLE IR")
    print("=" * 70)

    gen = PL0SemanticTripleGen(tokens, symtab)
    triples, symtab2, errors, cfg, dfg = gen.compile()

    if errors:
        print("[SEMANTIC ERRORS]")
        for e in errors:
            print(e)
        return

    print("---- SYMBOL TABLE (after semantic) ----")
    print(dump_symbol_table_full(symtab2))

    print("\n---- TRIPLES ----")
    print(format_triple_listing(triples))

    print("\n---- CFG ----")
    print(cfg.to_dot())

    print("\n---- DFG ----")
    print(dfg.to_dot())

# 入口
if __name__ == "__main__":
    main()
