package com.myai.my_ai_assistant.Service;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.http.*;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Service;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.util.MultiValueMap;
import org.springframework.web.client.RestTemplate;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;

@Service
public class PacAccessibilityService {

    private final RestTemplate restTemplate;
    private final String pacServiceUrl;


    @Value("${pac.service.token:}")
    private String pacApiToken;

    public PacAccessibilityService(
            @Value("${pac.service.url:http://127.0.0.1:8090}")
            String pacServiceUrl) {

        this.pacServiceUrl = pacServiceUrl;

        SimpleClientHttpRequestFactory factory =
                new SimpleClientHttpRequestFactory();

        factory.setConnectTimeout(10000);
        factory.setReadTimeout(1900000);

        this.restTemplate = new RestTemplate(factory);


        this.restTemplate.getInterceptors().add(
                (request, body, execution) -> {

                    if (pacApiToken != null && !pacApiToken.isBlank()) {
                        request.getHeaders().set("X-PAC-Token", pacApiToken);
                    }

                    return execution.execute(request, body);
                }
        );
    }

    public ResponseEntity<String> checkPdf(
            MultipartFile file) throws IOException {

        ByteArrayResource resource =
                new ByteArrayResource(file.getBytes()) {

            @Override
            public String getFilename() {
                return file.getOriginalFilename();
            }
        };

        HttpHeaders fileHeaders = new HttpHeaders();
        fileHeaders.setContentType(MediaType.APPLICATION_PDF);

        HttpEntity<ByteArrayResource> filePart =
                new HttpEntity<>(resource, fileHeaders);

        MultiValueMap<String, Object> body =
                new LinkedMultiValueMap<>();

        body.add("file", filePart);

        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.MULTIPART_FORM_DATA);

        HttpEntity<MultiValueMap<String, Object>> request =
                new HttpEntity<>(body, headers);

        return restTemplate.exchange(
                pacServiceUrl + "/api/pac/check",
                HttpMethod.POST,
                request,
                String.class
        );
    }


    public ResponseEntity<byte[]> downloadReport(String reportName) {

        return restTemplate.getForEntity(
                pacServiceUrl + "/api/pac/report/{reportName}",
                byte[].class,
                reportName
        );
    }

    public ResponseEntity<String> health() {

        return restTemplate.getForEntity(
                pacServiceUrl + "/health",
                String.class
        );
    }
}
