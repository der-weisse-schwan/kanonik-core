# BPMN ↔ code: findings

4 findings · 1 process and 0 decisions in the models · 5 classes in the code

| Rule | Findings | What happens in production |
|---|---|---|
| Process start without model (`start_ohne_modell`) | 1 | The start fails at runtime. |
| Job without worker (`job_ohne_worker`) | 1 | Instances get stuck at this step. |
| Worker without model (`worker_ohne_job`) | 1 | Dead code, or a typo in the job type. |
| Variable name mismatch (`variable_abweichend`) | 1 | The value never arrives; decisions work with empty data. |

## Process start without model (`start_ohne_modell`)

- **B01 Process urlaubsAntrag is started but not modelled** (mismatch, fix in: model and code)  
  UrlaubController.beantragen starts urlaubsAntrag; the models in the repository are called urlaubsantrag.
  - Evidence: `src/main/java/de/beispiel/urlaub/UrlaubController.java: UrlaubController.beantragen`

## Job without worker (`job_ohne_worker`)

- **B03 Job VertretungInformieren has no worker** (missing, fix in: code)  
  'Vertretung informieren' (src/main/resources/urlaubsantrag.bpmn) expects a worker for the job type VertretungInformieren; no code handles it – the process stops at this point.
  - Evidence: `src/main/resources/urlaubsantrag.bpmn: Vertretung`

## Worker without model (`worker_ohne_job`)

- **B02 Worker for VertretungBenachrichtigen without model** (mismatch, fix in: model)  
  VertretungBenachrichtigen.execute handles the job type VertretungBenachrichtigen, which no model in the repository mentions (typo in the model or in the code, or a model is missing).
  - Evidence: `src/main/java/de/beispiel/urlaub/VertretungBenachrichtigen.java: VertretungBenachrichtigen.execute`

## Variable name mismatch (`variable_abweichend`)

- **B04 Variable mitarbeiterID instead of mitarbeiterId** (mismatch, fix in: code)  
  src/main/java/de/beispiel/urlaub/ResturlaubPruefen.java: ResturlaubPruefen.execute reads mitarbeiterID; mitarbeiterId is written – the value does not arrive.
  - Evidence: `src/main/java/de/beispiel/urlaub/ResturlaubPruefen.java: ResturlaubPruefen.execute`

