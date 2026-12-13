# Playbook de Arquitetura — Angular (v20+ / Standalone + Signals + Vitest)

## 1. Estrutura de Pastas

```text
frontend/
├── e2e/                     # Testes E2E Playwright (*.spec.ts por jornada)
└── src/
    ├── testing/             # Fakes, builders e fixtures compartilhados (PROIBIDO importar em produção)
    └── app/
        ├── core/            # Singletons, clientes HTTP por domínio, interceptors, config
        ├── features/        # Páginas e componentes por domínio (ex: catalog/, detail/, sync/)
        └── shared/          # Componentes de apresentação, pipes e utilitários reutilizáveis
```

## 2. Convenção de Testes (Co-located + `src/testing/` + `e2e/`)

| Tipo | Local | Regra |
| :--- | :--- | :--- |
| Unit / Componente / Serviço | Ao lado do arquivo (`<nome>.spec.ts`) | Convenção oficial Angular/Vitest; mantém `tsconfig.app.json` limpo e zero busca extra para agentes |
| Fakes / Builders / Fixtures compartilhados | `src/testing/` | Ex: `src/testing/pokemon-api.fake.ts`; nunca importado em código de produção |
| E2E (Browser real) | `frontend/e2e/` | Playwright por jornada de usuário, com `page.route` para isolar API externa |

## 3. Boas Práticas Obrigatórias

- Componentes standalone, Signals (`signal`, `computed`, `input`, `output`), `takeUntilDestroyed` para observables.
- Separe modelos e serviços por responsabilidade (evite um único serviço "Deus" misturando domínios distintos).
- Cobertura Vitest >= 90% de linhas configurada em `angular.json` (`coverageThresholds.lines: 90`).
- Acessibilidade básica obrigatória (`aria-label`, `role="status"` / `role="alert"`, navegação por teclado, contraste adequado).
