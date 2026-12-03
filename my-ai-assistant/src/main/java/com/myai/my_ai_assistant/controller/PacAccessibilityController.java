package com.myai.my_ai_assistant.controller;

import com.myai.my_ai_assistant.Service.PacAccessibilityService;

import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.HttpStatusCodeException;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.util.Map;
import java.util.Locale;



import java.security.Principal;
import java.util.concurrent.ConcurrentHashMap;
import tools.jackson.databind.ObjectMapper;
@RestController
@RequestMapping("/api/pac")
public class PacAccessibilityController {

    private final PacAccessibilityService pacService;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private final Map<String, String> reportOwners =
            new ConcurrentHashMap<>();

    public PacAccessibilityController(
            PacAccessibilityService pacService) {

        this.pacService = pacService;
    }

    @GetMapping("/health")
    public ResponseEntity<?> health() {

        try {
            return pacService.health();

        } catch (Exception e) {

            return ResponseEntity.status(503).body(
                    Map.of(
                            "status", "DOWN",
                            "message", "Document scanning service is unavailable"
                    )
            );
        }
    }

    @PostMapping(
            value = "/check",
            consumes = MediaType.MULTIPART_FORM_DATA_VALUE
    )
    public ResponseEntity<?> checkPdf(
            @RequestParam("file") MultipartFile file,
            Principal principal) {

        if (principal == null) {
            return ResponseEntity.status(401).build();
        }

        if (file.isEmpty()) {

            return ResponseEntity.badRequest().body(
                    Map.of("message", "Please upload a PDF file")
            );
        }

        String filename = file.getOriginalFilename();

        if (filename == null ||
                !filename.toLowerCase(Locale.ROOT).endsWith(".pdf")) {

            return ResponseEntity.badRequest().body(
                    Map.of("message", "Only PDF files are supported")
            );
        }

        if (file.getSize() > 50L * 1024 * 1024) {

            return ResponseEntity.status(413).body(
                    Map.of("message", "Maximum file size is 50 MB")
            );
        }

        try {

            ResponseEntity<String> response =
                    pacService.checkPdf(file);

            if (response.getStatusCode().is2xxSuccessful()
                    && response.getBody() != null) {

                var result = objectMapper.readTree(response.getBody());

                String reportName = result
                        .path("reportFilename")
                        .asText("");

                if (!reportName.isBlank()) {
                    reportOwners.put(
                            reportName,
                            principal.getName()
                    );
                }
            }

            return response;

        } catch (HttpStatusCodeException e) {

            return ResponseEntity.status(e.getStatusCode())
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(e.getResponseBodyAsString());

        } catch (ResourceAccessException e) {

            return ResponseEntity.status(503).body(
                    Map.of(
                            "message",
                            "Document scanning service is unavailable or timed out"
                    )
            );

        } catch (IOException e) {

            return ResponseEntity.status(500).body(
                    Map.of("message", "Unable to process PDF file")
            );
        }
    }




    @GetMapping("/report/{reportName}")
    public ResponseEntity<?> downloadReport(
            @PathVariable String reportName,
            Principal principal) {

        if (principal == null) {
            return ResponseEntity.status(401).build();
        }

        if (!reportName.matches(
                "[a-f0-9]{32}_PAC_UA_Report_[0-9]{8}_[0-9]{6}\\.pdf"
        )) {
            return ResponseEntity.notFound().build();
        }

        if (!principal.getName().equals(
                reportOwners.get(reportName))) {

            return ResponseEntity.notFound().build();
        }

        try {

            ResponseEntity<byte[]> response =
                    pacService.downloadReport(reportName);

            return ResponseEntity.ok()
                    .contentType(MediaType.APPLICATION_PDF)
                    .header(
                            HttpHeaders.CONTENT_DISPOSITION,
                            "attachment; filename=\"Enablr-Accessibility-Report.pdf\""
                    )
                    .cacheControl(CacheControl.noStore())
                    .body(response.getBody());

        } catch (HttpStatusCodeException e) {

            return ResponseEntity
                    .status(e.getStatusCode())
                    .build();

        } catch (ResourceAccessException e) {

            return ResponseEntity.status(503).body(
                    Map.of(
                            "message",
                            "Report download is currently unavailable"
                    )
            );
        }
    }
}
