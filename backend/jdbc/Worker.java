package qrm.jdbc;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.ResultSet;
import java.sql.ResultSetMetaData;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public final class Worker {
    private Worker() {}

    public static void main(String[] args) {
        System.setOut(new java.io.PrintStream(System.out, true, StandardCharsets.UTF_8));
        Map<String, String> input;
        try {
            input = readInput();
        } catch (RuntimeException ex) {
            System.out.println("{\"error\":\"WORKER_INPUT_INVALID\"}");
            return;
        }
        try {
            run(input);
        } catch (ClassNotFoundException ex) {
            System.out.println("{\"error\":\"DRIVER_CLASS_UNAVAILABLE\"}");
        } catch (SQLException ex) {
            String state = ex.getSQLState();
            if (state != null && !state.matches("[A-Za-z0-9]{5}")) {
                state = null;
            }
            int code = ex.getErrorCode();
            System.out.println("{\"error\":\"JDBC_OPERATION_FAILED\",\"sql_state\":"
                + quote(state) + ",\"vendor_code\":" + code + "}");
        } catch (LinkageError ex) {
            System.out.println("{\"error\":\"DRIVER_LOAD_FAILED\"}");
        } catch (RuntimeException ex) {
            System.out.println("{\"error\":\"JDBC_WORKER_FAILED\"}");
        }
    }

    private static Map<String, String> readInput() {
        Map<String, String> values = new LinkedHashMap<>();
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(System.in, StandardCharsets.US_ASCII))) {
            String line;
            while ((line = reader.readLine()) != null) {
                int delimiter = line.indexOf('=');
                if (delimiter <= 0) {
                    throw new IllegalArgumentException();
                }
                String key = line.substring(0, delimiter);
                String value = new String(Base64.getDecoder().decode(line.substring(delimiter + 1)),
                    StandardCharsets.UTF_8);
                if (values.putIfAbsent(key, value) != null) {
                    throw new IllegalArgumentException();
                }
            }
        } catch (Exception ex) {
            throw new IllegalArgumentException();
        }
        return values;
    }

    private static String required(Map<String, String> input, String key) {
        String value = input.get(key);
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException();
        }
        return value;
    }

    private static void run(Map<String, String> input) throws SQLException, ClassNotFoundException {
        Class.forName(required(input, "driver_class"));
        int timeout = Integer.parseInt(required(input, "timeout_seconds"));
        int maxRows = Integer.parseInt(required(input, "max_rows"));
        if (timeout < 1 || timeout > 120 || maxRows < 1 || maxRows > 10000) {
            throw new IllegalArgumentException();
        }
        DriverManager.setLoginTimeout(timeout);
        String user = input.getOrDefault("user", "");
        String password = input.getOrDefault("password", "");
        try (Connection connection = DriverManager.getConnection(
                required(input, "jdbc_url"), user, password)) {
            connection.setReadOnly(true);
            String product = connection.getMetaData().getDatabaseProductName();
            String productVersion = connection.getMetaData().getDatabaseProductVersion();
            String driverVersion = connection.getMetaData().getDriverVersion();
            String sql = input.getOrDefault("sql", "").trim();
            if (sql.isEmpty()) {
                System.out.println(result(product, productVersion, driverVersion,
                    List.of(), List.of(), List.of(), 0));
                return;
            }
            try (Statement statement = connection.createStatement()) {
                statement.setQueryTimeout(timeout);
                statement.setMaxRows(maxRows + 1);
                try (ResultSet rows = statement.executeQuery(sql)) {
                    ResultSetMetaData metadata = rows.getMetaData();
                    List<String> columns = new ArrayList<>();
                    List<String> types = new ArrayList<>();
                    for (int i = 1; i <= metadata.getColumnCount(); i++) {
                        columns.add(metadata.getColumnLabel(i));
                        types.add(metadata.getColumnTypeName(i));
                    }
                    List<List<String>> values = new ArrayList<>();
                    while (rows.next()) {
                        if (values.size() == maxRows) {
                            throw new SQLException("row limit exceeded", "QRM_LIMIT", 0);
                        }
                        List<String> row = new ArrayList<>();
                        for (int i = 1; i <= metadata.getColumnCount(); i++) {
                            row.add(rows.getString(i));
                        }
                        values.add(row);
                    }
                    System.out.println(result(product, productVersion, driverVersion,
                        columns, types, values, values.size()));
                }
            }
        }
    }

    private static String result(String product, String productVersion, String driverVersion,
            List<String> columns, List<String> types, List<List<String>> rows, int count) {
        StringBuilder json = new StringBuilder("{\"database_product\":")
            .append(quote(product)).append(",\"database_version\":").append(quote(productVersion))
            .append(",\"driver_version\":").append(quote(driverVersion))
            .append(",\"columns\":").append(strings(columns))
            .append(",\"types\":").append(strings(types)).append(",\"rows\":[");
        for (int i = 0; i < rows.size(); i++) {
            if (i > 0) json.append(',');
            json.append(strings(rows.get(i)));
        }
        return json.append("],\"count\":").append(count).append('}').toString();
    }

    private static String strings(List<String> values) {
        StringBuilder json = new StringBuilder("[");
        for (int i = 0; i < values.size(); i++) {
            if (i > 0) json.append(',');
            json.append(quote(values.get(i)));
        }
        return json.append(']').toString();
    }

    private static String quote(String value) {
        if (value == null) return "null";
        StringBuilder json = new StringBuilder("\"");
        for (int i = 0; i < value.length(); i++) {
            char character = value.charAt(i);
            if (character == '"' || character == '\\') {
                json.append('\\').append(character);
            } else if (character < 0x20) {
                json.append(String.format("\\u%04x", (int) character));
            } else {
                json.append(character);
            }
        }
        return json.append('"').toString();
    }
}
