# Playbook de Arquitetura — Java 21+ / Spring Boot 4

## 1. Layout de Pacotes (Feature-First com Camadas Internas)

Mantenha a **feature no 1º nível** (coesão e fronteiras claras) e **camadas no 2º nível** (familiar e legível):

```text
<base-package>
├── <App>Application.java
├── shared/
│   ├── config/        # @ConfigurationProperties (records), beans transversais (RestClient, Clock)
│   └── exception/     # GlobalExceptionHandler único (ProblemDetail RFC 9457) + exceções base
├── <feature>/
│   ├── controller/    # @RestController — apenas HTTP (binding, validação, status code)
│   ├── service/       # regras de aplicação, @Transactional, orquestração
│   ├── repository/    # Spring Data + Specifications
│   ├── domain/        # @Entity, value objects, enums de domínio
│   ├── dto/           # records de request/response (1 tipo público por arquivo) + mapper estático
│   ├── exception/     # exceções de negócio da feature (se houver)
│   └── client/        # integração externa (se a feature chamar API externa)
```

## 2. Direção de Dependência (Obrigatória — validar com ArchUnit)

- `controller -> service -> repository` | `service -> domain` | `controller -> dto`
- `controller` **NUNCA** importa `repository` nem retorna `@Entity` diretamente.
- `domain` **NUNCA** importa `dto`, `controller` nem `org.springframework.web..`.
- `repository` **NUNCA** importa `service` nem `controller`.
- Features não acessam camadas internas umas das outras (comunicação via `service` público ou evento). `shared` não importa features.
- **Um único** `@RestControllerAdvice` global em `shared/exception` retornando `ProblemDetail` (ou formato único do projeto). Proibido criar handler de erro duplicado por feature.

## 3. Guarda-Corpos Anti-Over-Engineering

- **NÃO** crie interface para `Service` com uma única implementação.
- **NÃO** duplique `@Entity` em modelo de domínio separado enquanto não divergirem (Clean Architecture pragmática).
- **NÃO** crie classe por use-case nem MapStruct sem justificativa explícita no RFC; use mappers estáticos no `dto/` (`PokemonDetailResponse.from(...)`).
- Use interface/porta **apenas** na fronteira com sistemas externos (`client/`) quando facilitar testes.
- **NÃO** crie sub-pacotes vazios.
- **1 tipo público por arquivo** (exceto payloads privados de cliente externo em `client/`).

## 4. Testes e Garantia Automatizada

- Adicione `com.tngtech.archunit:archunit-junit5` com `ArchitectureTest` validando as camadas acima no `mvn test`.
- Meta de cobertura de linhas JaCoCo >= 90% (excluindo apenas `*Application.class`).
