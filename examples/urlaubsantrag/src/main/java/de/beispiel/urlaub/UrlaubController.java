package de.beispiel.urlaub;

import java.util.Map;
import org.camunda.bpm.engine.RuntimeService;
import org.springframework.web.bind.annotation.*;

/** Erfundenes Beispiel: nimmt Urlaubsanträge entgegen und startet den Prozess. */
@RestController
@RequestMapping("/urlaub")
public class UrlaubController {

    private final RuntimeService runtimeService;

    public UrlaubController(RuntimeService runtimeService) {
        this.runtimeService = runtimeService;
    }

    @PostMapping
    public String beantragen(@RequestBody Map<String, Object> antrag) {
        Map<String, Object> variablen = Map.of("mitarbeiterId", antrag.get("mitarbeiterId"), "tage", antrag.get("tage"));
        return runtimeService.startProcessInstanceByKey("urlaubsAntrag", variablen).getId();
    }
}
