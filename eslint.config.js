import js from "@eslint/js";
import tseslint from "typescript-eslint";

const noComments = {
  rules: {
    "no-comments": {
      meta: {
        type: "problem",
        docs: { description: "Disallow all comments" },
        schema: [],
        messages: { unexpected: "Comments are not allowed." },
      },
      create(context) {
        return {
          Program() {
            for (const comment of context.sourceCode.getAllComments()) {
              context.report({ loc: comment.loc, messageId: "unexpected" });
            }
          },
        };
      },
    },
  },
};

export default tseslint.config(
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["frontend/src/**/*.ts"],
    plugins: { local: noComments },
    rules: {
      "local/no-comments": "error",
      "no-restricted-properties": [
        "error",
        { object: "document", property: "write", message: "document.write is banned." },
      ],
      "no-restricted-syntax": [
        "error",
        {
          selector: "CallExpression[callee.property.name='insertAdjacentHTML']",
          message: "insertAdjacentHTML is banned.",
        },
        {
          selector: "AssignmentExpression[left.property.name='innerHTML']",
          message: "innerHTML is banned.",
        },
        {
          selector: "AssignmentExpression[left.property.name='outerHTML']",
          message: "outerHTML is banned.",
        },
        {
          selector: "AssignmentExpression[left.property.name='style']",
          message: "Inline styles are banned.",
        },
      ],
    },
  },
  {
    ignores: ["node_modules/**", "src/web_ui/static/**"],
  },
);
