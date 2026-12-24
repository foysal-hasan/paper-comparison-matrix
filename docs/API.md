# API of Paper comparison matrix

Create a key on the account page and send it as `Authorization: Bearer <key>`. Errors have a `code` and a `message` that can be shown to people. A running service describes every field at `/docs`.

| Status | Meaning |
|---|---|
| 202 | Accepted; the result follows in the background |
| 401, 403 | Not signed in, or not allowed |
| 402 | A limit of the plan is reached |
| 404 | Not found, also for things of other customers |
| 409 | Somebody else changed it first |
| 422 | The input cannot be used; the message says why |
| 429 | Too many requests; `Retry-After` says how long to wait |

## Paper comparison matrix

| Route | What it does |
|---|---|
| `POST /api/v1/paper-comparison-matrix/matrices` | Starts with four columns that text rules can fill: method, sample, main result and limitations. |
| `GET /api/v1/paper-comparison-matrix/matrices` | The newest first, without their papers. |
| `POST /api/v1/paper-comparison-matrix/matrices/example` | Three invented papers about naps at work. |
| `GET /api/v1/paper-comparison-matrix/matrices/{matrix_id}` | A matrix with its columns. Read its papers and cells separately. |
| `DELETE /api/v1/paper-comparison-matrix/matrices/{matrix_id}` | Also deletes its papers and cells. |
| `POST /api/v1/paper-comparison-matrix/matrices/{matrix_id}/columns` | A question for every paper. It is filled by the AI or by hand. |
| `DELETE /api/v1/paper-comparison-matrix/matrices/{matrix_id}/columns/{column_id}` | Also deletes the cells of this column. |
| `POST /api/v1/paper-comparison-matrix/matrices/{matrix_id}/fill` | Fills cells in the background: read the papers until no `fill_status` is `working`. Cells that a person wrote or approved are kept. `ai` sends the text of the papers to the AI provider. |
| `GET /api/v1/paper-comparison-matrix/matrices/{matrix_id}/export.{kind}` | Cells without proof are marked [UNVERIFIED]. The CSV also has quotes and approvals. |
| `POST /api/v1/paper-comparison-matrix/matrices/{matrix_id}/papers` | One PDF, .txt or .md file. It is read in the background: read the paper until its status is no longer `reading`. |
| `GET /api/v1/paper-comparison-matrix/matrices/{matrix_id}/papers` | The rows of the matrix with their cells, without the text of the papers. |
| `GET /api/v1/paper-comparison-matrix/matrices/{matrix_id}/papers/{paper_id}` | One row with the text of the paper. |
| `PUT /api/v1/paper-comparison-matrix/matrices/{matrix_id}/papers/{paper_id}` | Fails if somebody else changed the title since you saw it. |
| `DELETE /api/v1/paper-comparison-matrix/matrices/{matrix_id}/papers/{paper_id}` | Also deletes its text and cells. |
| `PUT /api/v1/paper-comparison-matrix/matrices/{matrix_id}/papers/{paper_id}/cells/{column_id}` | Your quote gets the same checks as the AI's. An edit takes an approval back. |
| `PUT /api/v1/paper-comparison-matrix/matrices/{matrix_id}/papers/{paper_id}/cells/{column_id}/approval` | Approves a cell as you saw it, or takes the approval back. |

## Sign in

| Route | What it does |
|---|---|
| `POST /api/v1/auth/register` | Create an account and an organization. Always answers the same, also when the address is known. |
| `POST /api/v1/auth/verify` | Confirm an email address with the token from the message. |
| `POST /api/v1/auth/login` | Sign in and get the session cookie. |
| `POST /api/v1/auth/logout` | End this session. |
| `POST /api/v1/auth/request-reset` | Send a link for a new password, if the account exists. |
| `POST /api/v1/auth/reset` | Choose a new password with the token from the message. Ends every session. |
| `POST /api/v1/auth/accept-invitation` | Join an organization with the token from the invitation. |

## Account

| Route | What it does |
|---|---|
| `GET /api/v1/account/me` | Who is signed in, and for which organization. |
| `GET /api/v1/account/members` | The people in your organization. |
| `POST /api/v1/account/invitations` | Invite somebody by email. Needs the admin role. |
| `DELETE /api/v1/account/members/{user_id}` | Remove somebody from your organization. Needs the admin role. |
| `GET /api/v1/account/api-keys` | Your organization's API keys, without the keys themselves. |
| `POST /api/v1/account/api-keys` | Create a key for your own programs. It is shown only once. |
| `DELETE /api/v1/account/api-keys/{key_id}` | Make a key useless at once. |
| `GET /api/v1/account/ai-usage` | AI cost of your organization this month, and its limit. |
| `GET /api/v1/account/history` | The latest 100 changes to members, keys and plan. |
| `GET /api/v1/products` | The products of this service. |
