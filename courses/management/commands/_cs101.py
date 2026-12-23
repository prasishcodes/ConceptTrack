"""CS101 course content for the seed command, in C."""

E, M, H = "EASY", "MEDIUM", "HARD"

# key: (name, description, order, major exam topic, prerequisite keys)
CONCEPTS = {
    "vars": ("Variables & Data Types", "Primitive types, memory slots, and assignment.", 1, False, []),
    "loops": ("Loops & Iteration", "For/while loops, loop bounds, and termination.", 2, False, ["vars"]),
    "funcs": ("Functions & Scope", "Parameters, return values, and local vs global scope.", 3, False, ["loops"]),
    "ptrs": ("Pointers & Memory", "Addresses, dereferencing, and aliasing.", 4, True, ["funcs"]),
    "rec": ("Recursion", "Base cases, recursive calls, and the call stack.", 5, True, ["funcs"]),
}

# key: (concept, label, description)
MISCONCEPTIONS = {
    "equation": ("vars", "Reading assignment as an equation", "= copies the value on the right into the variable on the left once. It does not keep the two equal afterwards."),
    "intdiv": ("vars", "Expecting integer division to keep decimals", "Dividing two ints gives an int, so the fraction is dropped before the result is stored anywhere."),
    "offbyone": ("loops", "Counting one pass too many or too few", "i < n runs for 0 to n - 1, which is n passes. i <= n runs once more."),
    "stale": ("loops", "Assuming the loop variable updates by itself", "A while loop only ends if something inside it changes the condition."),
    "scope": ("funcs", "Assuming local variables persist outside function scope", "Students expect changes to an unreturned local variable to update caller state."),
    "print": ("funcs", "Confusing printing with returning", "printf shows a value on the screen. Only return hands it back to the caller."),
    "deref": ("ptrs", "Confusing address-of (&) with dereference (*)", "Students treat *p and &x as interchangeable without tracking memory indirection."),
    "alias": ("ptrs", "Assuming pointer reassignment copies pointee value", "Students think changing what a pointer points to modifies the original variable."),
    "nobase": ("rec", "Forgetting that recursion needs a base case", "Without a case that returns directly, every call makes another one until the stack runs out."),
    "order": ("rec", "Ignoring the work done after the recursive call", "Statements after the call wait on the stack and run in reverse order as the calls return."),
}

# (concept, level, use, prompt, correct option, [(wrong option, misconception or None)])
# use is "" for practice, "followup" or "exam"
QUESTIONS = [
    ("vars", E, "", "Which type stores a single character in C?", "char", [("int[]", None), ("float", None)]),
    ("vars", E, "", "int a = 5; int b = a; a = 9;\nWhat is b?", "5", [("9", "equation"), ("14", None)]),
    ("vars", E, "", "What is stored in x after int x = 7 / 2;?", "3", [("3.5", "intdiv"), ("4", None)]),
    ("vars", M, "", "float f = 7 / 2;\nWhat is f?", "3.0", [("3.5", "intdiv"), ("4.0", None)]),
    ("vars", M, "", "int x = 1; int y = x + 1; x = 10;\nWhat is y?", "2", [("11", "equation"), ("10", None)]),
    ("vars", H, "", "Which expression gives 3.5?", "(float)7 / 2", [("(float)(7 / 2)", "intdiv"), ("7 / 2", "intdiv")]),
    ("vars", H, "", "int a = 1, b = 2; a = b; b = a;\nWhat are a and b?", "2 and 2", [("2 and 1", "equation"), ("1 and 2", None)]),
    ("vars", E, "followup", "int p = 3; int q = p; p = p + 1;\nWhat is q?", "3", [("4", "equation"), ("7", None)]),
    ("vars", M, "followup", "double d = 9 / 4;\nWhat is d?", "2.0", [("2.25", "intdiv"), ("3.0", None)]),
    ("vars", M, "exam", "int m = 4; int n = m * 2; m = 0;\nWhat is n?", "8", [("0", "equation"), ("4", None)]),
    ("vars", H, "exam", "What does printf(\"%d\", 5 / 2 * 2); print?", "4", [("5", "intdiv"), ("2", None)]),
    ("loops", E, "", "How many times does for (int i = 0; i < 4; i++) run its body?", "4", [("3", "offbyone"), ("5", "offbyone")]),
    ("loops", E, "", "Which loop always runs its body at least once?", "do while", [("while", None), ("for", None)]),
    ("loops", E, "", "int i = 0; while (i < 3) { printf(\"%d\", i); }\nWhat happens?", "It prints 0 forever", [("It prints 012", "stale"), ("It prints nothing", None)]),
    ("loops", M, "", "How many passes does for (int i = 1; i <= 10; i += 3) make?", "4", [("3", "offbyone"), ("10", None)]),
    ("loops", M, "", "int n = 5; while (n > 0) { n--; }\nWhat is n afterwards?", "0", [("1", "offbyone"), ("5", "stale")]),
    ("loops", H, "", "int a[5]; for (int i = 0; i <= 5; i++) a[i] = 0;\nWhat is wrong?", "The last pass writes past the end of the array", [("Nothing, it fills all five elements", "offbyone"), ("The array needs a size of 4", None)]),
    ("loops", H, "", "How often does the inner body run in\nfor (int i = 0; i < 3; i++) for (int j = i; j < 3; j++) ...?", "6", [("9", None), ("3", "offbyone")]),
    ("loops", E, "followup", "How many times does for (int i = 1; i < 6; i++) run its body?", "5", [("6", "offbyone"), ("4", "offbyone")]),
    ("loops", M, "followup", "int k = 8; while (k > 2) { k = k / 2; }\nWhat is k afterwards?", "2", [("4", "offbyone"), ("8", "stale")]),
    ("loops", M, "exam", "How many stars does for (int i = 0; i <= 6; i += 2) printf(\"*\"); print?", "4", [("3", "offbyone"), ("6", None)]),
    ("loops", H, "exam", "int s = 0; for (int i = 1; i < 5; i++) s += i;\nWhat is s?", "10", [("15", "offbyone"), ("6", "offbyone")]),
    ("funcs", E, "", "What does a function with return type void give back?", "Nothing", [("0", None), ("The last value it printed", "print")]),
    ("funcs", E, "", "void set(int n) { n = 9; }\nint x = 1; set(x);\nWhat is x?", "1", [("9", "scope"), ("0", None)]),
    ("funcs", E, "", "int sq(int n) { return n * n; }\nWhat does sq(4) evaluate to?", "16", [("Nothing until it is printed", "print"), ("8", None)]),
    ("funcs", M, "", "What happens if a function modifies a local variable n without returning it?", "The caller's variable remains unchanged unless passed/returned properly", [("The caller's variable is automatically updated", "scope")]),
    ("funcs", M, "", "A function computes a total and calls printf on it, with no return.\nCan the caller store that total?", "No, it was shown but not handed back", [("Yes, from the printed output", "print"), ("Yes, by using the same variable name", "scope")]),
    ("funcs", H, "", "int x = 5; void f(void) { int x = 2; x++; }\nAfter f(), what is the global x?", "5", [("3", "scope"), ("6", "scope")]),
    ("funcs", H, "", "int f(void) { static int c = 0; return ++c; }\nWhat does the third call return?", "3", [("1", None), ("0", None)]),
    ("funcs", E, "followup", "void add(int a) { a = a + 5; }\nint t = 10; add(t);\nWhat is t?", "10", [("15", "scope"), ("5", None)]),
    ("funcs", M, "followup", "Which line lets the caller use the result of a function?", "return sum;", [("printf(\"%d\", sum);", "print"), ("int sum;", "scope")]),
    ("funcs", M, "exam", "void swap(int a, int b) { int t = a; a = b; b = t; }\nint x = 1, y = 2; swap(x, y);\nWhat are x and y?", "1 and 2", [("2 and 1", "scope"), ("1 and 1", None)]),
    ("funcs", H, "exam", "int g(int n) { n = n * 2; return n + 1; }\nint n = 3; int r = g(n);\nWhat are n and r?", "3 and 7", [("6 and 7", "scope"), ("3 and 6", None)]),
    ("ptrs", E, "", "If int x = 10; int *p = &x;, what does *p evaluate to?", "10", [("The memory address of x", "deref"), ("0 (null)", None)]),
    ("ptrs", E, "", "Which expression gives the address of x?", "&x", [("*x", "deref"), ("x*", None)]),
    ("ptrs", E, "", "int x = 3; int *p = &x; *p = 8;\nWhat is x?", "8", [("3", "alias"), ("An address", "deref")]),
    ("ptrs", M, "", "int a = 1, b = 2; int *p = &a; p = &b;\nWhat is a?", "1", [("2", "alias"), ("The address of b", "deref")]),
    ("ptrs", M, "", "int x = 5; int *p = &x; int *q = p; *q = 7;\nWhat is *p?", "7", [("5", "alias"), ("The address of q", "deref")]),
    ("ptrs", H, "", "int a[3] = {4, 5, 6}; int *p = a;\nWhat is *(p + 1)?", "5", [("The address of a[1]", "deref"), ("6", None)]),
    ("ptrs", H, "", "void set(int *n) { *n = 9; }\nint x = 1; set(&x);\nWhat is x?", "9", [("1", "alias"), ("The address of n", "deref")]),
    ("ptrs", E, "followup", "int y = 6; int *r = &y;\nWhich expression has the value 6?", "*r", [("r", "deref"), ("&r", "deref")]),
    ("ptrs", M, "followup", "int a = 4, b = 9; int *p = &a; p = &b; *p = 0;\nWhat are a and b?", "4 and 0", [("0 and 9", "alias"), ("0 and 0", "alias")]),
    ("ptrs", M, "exam", "int c = 2; int *p = &c; *p = *p + 1;\nWhat is c?", "3", [("2", "alias"), ("The address of c plus 1", "deref")]),
    ("ptrs", H, "exam", "int a[4] = {1, 2, 3, 4}; int *p = a + 2;\nWhat is *p + 1?", "4", [("3", None), ("The address of a[3]", "deref")]),
    ("rec", E, "", "What stops a recursive function?", "A base case that returns without calling itself", [("The compiler limits it", "nobase"), ("The main function ends it", None)]),
    ("rec", E, "", "int f(int n) { if (n == 0) return 0; return n + f(n - 1); }\nWhat is f(3)?", "6", [("3", "order"), ("0", None)]),
    ("rec", E, "", "int f(int n) { return f(n - 1); }\nWhat happens on f(3)?", "The calls never end and the stack overflows", [("It returns 0", "nobase"), ("It returns 3", None)]),
    ("rec", M, "", "void p(int n) { if (n == 0) return; p(n - 1); printf(\"%d\", n); }\nWhat does p(3) print?", "123", [("321", "order"), ("3", "order")]),
    ("rec", M, "", "How many calls does f(4) make in total, counting itself, if f(n) calls f(n - 1) until n is 0?", "5", [("4", None), ("It never stops", "nobase")]),
    ("rec", H, "", "int fib(int n) { if (n < 2) return n; return fib(n - 1) + fib(n - 2); }\nWhat is fib(5)?", "5", [("8", None), ("4", "order")]),
    ("rec", H, "", "int f(int n) { if (n == 0) return 1; return n * f(n - 2); }\nWhich call never reaches the base case?", "f(5)", [("f(4)", None), ("Every call reaches it", "nobase")]),
    ("rec", E, "followup", "int f(int n) { if (n == 1) return 1; return n * f(n - 1); }\nWhat is f(4)?", "24", [("4", "order"), ("10", None)]),
    ("rec", M, "followup", "void q(int n) { if (n == 0) return; printf(\"%d\", n); q(n - 1); printf(\"%d\", n); }\nWhat does q(2) print?", "2112", [("21", "order"), ("2121", "order")]),
    ("rec", M, "exam", "int g(int n) { if (n <= 1) return 1; return g(n / 2) + 1; }\nWhat is g(8)?", "4", [("3", None), ("1", "order")]),
    ("rec", H, "exam", "int h(int n) { if (n == 10) return 0; return h(n + 1) + 1; }\nWhich call never reaches the base case?", "h(11)", [("h(0)", None), ("None of them", "nobase")]),
]

# key: (title, [(slide heading, [lines])])
SLIDES = {
    "vars": ("Week 1 - Variables and Types", [
        ("A variable is a named slot in memory", ["int age = 20;", "", "int    the size and kind of value the slot holds", "age    the name you use for the slot", "20     the value copied into it"]),
        ("Assignment copies once", ["int a = 5;", "int b = a;    // b gets a copy of 5", "a = 9;        // b is still 5"]),
        ("int divided by int is an int", ["7 / 2          gives 3", "7.0 / 2        gives 3.5", "(float)7 / 2   gives 3.5"]),
    ]),
    "loops": ("Week 3 - Loops", [
        ("Three parts of a for loop", ["for (int i = 0; i < 4; i++)", "", "int i = 0    runs once at the start", "i < 4        checked before every pass", "i++          runs after every pass"]),
        ("Count the passes", ["i < 4     i is 0, 1, 2, 3       4 passes", "i <= 4    i is 0, 1, 2, 3, 4    5 passes"]),
        ("A while loop must change its condition", ["int i = 0;", "while (i < 3) {", "    printf(\"%d\", i);", "    i++;    // without this line it never ends", "}"]),
    ]),
    "funcs": ("Week 5 - Functions and Scope", [
        ("Arguments are copied", ["void set(int n) { n = 9; }", "", "int x = 1;", "set(x);    // n is a copy, x is still 1"]),
        ("Return hands a value back", ["int square(int n) { return n * n; }", "", "int y = square(4);    // y is 16"]),
        ("Printing is not returning", ["printf shows a value to the person at the screen.", "return gives a value to the code that made the call."]),
    ]),
    "ptrs": ("Week 7 - Pointers & Stack Frames Slides", [
        ("A pointer stores an address", ["int x = 10;", "int *p = &x;", "", "x     value 10          at address 0x1000", "p     value 0x1000      at address 0x2000"]),
        ("Follow the arrow with *", ["p     0x1000    the address", "*p    10        the value found there", "&x    0x1000    the address of x"]),
        ("Moving a pointer changes nothing else", ["int a = 1, b = 2;", "int *p = &a;", "p = &b;    // p points elsewhere, a is still 1", "*p = 7;    // now b is 7"]),
    ]),
    "rec": ("Week 9 - Recursion", [
        ("A function that calls itself", ["int sum(int n) {", "    if (n == 0) return 0;     // base case", "    return n + sum(n - 1);    // smaller problem", "}"]),
        ("Calls stack up, then return", ["sum(3) waits for sum(2)", "sum(2) waits for sum(1)", "sum(1) waits for sum(0), which returns 0", "", "0, then 1, then 3, then 6"]),
        ("Work after the call runs in reverse", ["void p(int n) {", "    if (n == 0) return;", "    p(n - 1);", "    printf(\"%d\", n);    // p(3) prints 123", "}"]),
    ]),
}


def slides_pdf(title, pages):
    """A small PDF with one slide per page, so the demo needs no PDF library."""

    def text(font, size, x, y, value):
        value = value.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        return f"BT /{font} {size} Tf {x} {y} Td ({value}) Tj ET"

    objects = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>")
    kids = []
    for number, (heading, lines) in enumerate(pages, 1):
        parts = [text("F1", 28, 56, 330, heading), text("F1", 11, 56, 32, f"{title}, {number} of {len(pages)}")]
        parts += [text("F2", 16, 56, 270 - 26 * i, line) for i, line in enumerate(lines)]
        stream = "\n".join(parts)
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 720 405] /Contents {len(objects)} 0 R "
            "/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>"
        )
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    table = "".join(f"{o:010d} 00000 n \n" for o in offsets)
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
    out += f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n"
    return out.encode("latin-1")
