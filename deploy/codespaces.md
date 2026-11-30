# Run AI Agent Team in a private GitHub Codespace

[Open or resume AI Agent Team in the browser](https://codespaces.new/komail6222-png/AI-Agent-Team-Course?quickstart=1).
Use a personal GitHub account with an available Codespaces allowance and create the suggested four-core
workspace. The first start installs the pinned Python environment, starts MySQL, builds the restricted Docker
test image and downloads the Ollama model. When it finishes, the **AI Agent Team workspace** port opens in
the browser. You can also open port **8000** from **Ports**. The first startup can take several minutes.

Keep both ports private. Each GitHub account owns its own workspace, database, generated files and
inference ledger. The second private port serves the isolated website preview. If the embedded preview
needs an additional GitHub sign-in, open **Open full website** in a separate tab. The web workspace starts
with actual local-model inference inside the Codespace using `qwen3.5:9b` on CPU and 30 bounded attempts.
The first response may take time. The provider reports a model or quota failure explicitly.

GitHub Free currently includes 120 core-hours and 15 GB-month of storage per personal account each month.
A four-core Codespace uses four core-hours per running hour. Stop the Codespace from the GitHub dashboard
when done. If your GitHub account has billing set up, review its Codespaces spending controls before starting.
[GitHub included usage](https://docs.github.com/en/billing/reference/product-usage-included).

A Codespace suspends when stopped or idle. Resume it from the same link. Download important generated ZIPs
before the Codespace is deleted. Use the [course GitHub repository](https://github.com/komail6222-png/AI-Agent-Team-Course)
as the stable forum link.
